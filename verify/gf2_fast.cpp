/**
 * gf2_fast.cpp — Bit-packed GF(2) linear algebra for quantum code search.
 *
 * OPTIONAL accelerator for the RIS hot paths (code-tier heuristic_distance,
 * circuit-tier circuit_tools.ris_dem). It is pinned as a build/runtime input
 * to the production validation closure, but everything here only PROPOSES
 * candidates -- a find counts as a refutation or witness only after the
 * pinned Python stack validates it (gate_changed._fast_refute,
 * circuit_tools.witness_errors). Every gate degrades to the pure-Python
 * search when this extension is absent (CI builds it via `make fast`, but a
 * missing or broken build can only make the gate shallower-and-warned, never
 * wrong).
 *
 * Build:  make fast        (or: python verify/setup_gf2_fast.py build_ext
 *                           --build-lib verify)
 *
 * Key speedup sources (measured ~28x single-thread, ~170x at 8 threads over
 * the numpy int8 path at n=400):
 *   - Row XOR is 1 word op per 64 columns (vs 1 byte op per column in numpy int8)
 *   - No Python interpreter overhead in RREF pivot loops
 *   - Hardware popcount for weight/inner-product computations
 *
 * Ported from the Sierpinski research sandbox; adds distance_rand_witness
 * (same search, but returns the best logical's support so callers can have
 * the trusted Python stack check it).
 */

#include <pybind11/pybind11.h>
#include <pybind11/numpy.h>
#include <pybind11/stl.h>

#include <vector>
#include <cstdint>
#include <algorithm>
#include <atomic>
#include <numeric>
#include <cassert>
#include <stdexcept>
#include <thread>

namespace py = pybind11;

// =====================================================================
//  Bit-packed GF(2) matrix
// =====================================================================

class GF2Matrix {
public:
    int rows_, cols_;
    int wpr_;  // words per row = ceil(cols / 64)
    std::vector<uint64_t> data_;  // row-major, wpr_ words per row

    GF2Matrix() : rows_(0), cols_(0), wpr_(0) {}

    GF2Matrix(int rows, int cols)
        : rows_(rows), cols_(cols), wpr_((cols + 63) / 64),
          data_((size_t)rows * ((cols + 63) / 64), 0ULL) {}

    // ---- element access ----
    bool get(int r, int c) const {
        return (data_[(size_t)r * wpr_ + c / 64] >> (c % 64)) & 1;
    }
    void set(int r, int c, bool v) {
        uint64_t& w = data_[(size_t)r * wpr_ + c / 64];
        uint64_t mask = uint64_t(1) << (c % 64);
        w = v ? (w | mask) : (w & ~mask);
    }

    // ---- row pointers ----
    uint64_t* row_ptr(int r) { return &data_[(size_t)r * wpr_]; }
    const uint64_t* row_ptr(int r) const { return &data_[(size_t)r * wpr_]; }

    // ---- row operations (the hot inner loop) ----
    void xor_rows(int dst, int src) {
        uint64_t* d = row_ptr(dst);
        const uint64_t* s = row_ptr(src);
        for (int w = 0; w < wpr_; ++w) d[w] ^= s[w];
    }
    void swap_rows(int r1, int r2) {
        uint64_t* a = row_ptr(r1);
        uint64_t* b = row_ptr(r2);
        for (int w = 0; w < wpr_; ++w) std::swap(a[w], b[w]);
    }
    void copy_row_from(int dst, const GF2Matrix& src, int src_r) {
        uint64_t* d = row_ptr(dst);
        const uint64_t* s = src.row_ptr(src_r);
        for (int w = 0; w < wpr_; ++w) d[w] = s[w];
    }
    int row_weight(int r) const {
        const uint64_t* p = row_ptr(r);
        int wt = 0;
        for (int i = 0; i < wpr_; ++i) wt += __builtin_popcountll(p[i]);
        return wt;
    }
    bool row_is_zero(int r) const {
        const uint64_t* p = row_ptr(r);
        for (int i = 0; i < wpr_; ++i)
            if (p[i]) return false;
        return true;
    }

    // ---- numpy conversion ----
    static GF2Matrix from_numpy(py::array_t<int8_t> arr) {
        if (arr.ndim() != 2)
            throw std::runtime_error("GF2Matrix::from_numpy: expected 2D array");
        auto buf = arr.unchecked<2>();
        int rows = (int)buf.shape(0), cols = (int)buf.shape(1);
        GF2Matrix m(rows, cols);
        for (int r = 0; r < rows; ++r)
            for (int c = 0; c < cols; ++c)
                if (buf(r, c) & 1)
                    m.data_[(size_t)r * m.wpr_ + c / 64] |=
                        uint64_t(1) << (c % 64);
        return m;
    }

    py::array_t<int8_t> to_numpy() const {
        py::array_t<int8_t> arr({rows_, cols_});
        auto buf = arr.mutable_unchecked<2>();
        for (int r = 0; r < rows_; ++r) {
            const uint64_t* row = row_ptr(r);
            for (int c = 0; c < cols_; ++c)
                buf(r, c) = (int8_t)((row[c / 64] >> (c % 64)) & 1);
        }
        return arr;
    }

    // ---- structural helpers ----
    GF2Matrix first_n_rows(int n) const {
        n = std::min(n, rows_);
        GF2Matrix m(n, cols_);
        for (int r = 0; r < n; ++r)
            m.copy_row_from(r, *this, r);
        return m;
    }
};


// =====================================================================
//  GF(2) RREF — standard pivot, but with 64-wide word XOR
// =====================================================================

struct RREFResult {
    GF2Matrix matrix;
    std::vector<int> pivots;
};

RREFResult gf2_rref(GF2Matrix M) {
    // M is passed by value (copy)
    int rows = M.rows_, cols = M.cols_;
    std::vector<int> pivots;
    int r = 0;
    for (int c = 0; c < cols && r < rows; ++c) {
        // find pivot in column c at or below row r
        int piv = -1;
        for (int i = r; i < rows; ++i) {
            if (M.get(i, c)) { piv = i; break; }
        }
        if (piv < 0) continue;
        if (piv != r) M.swap_rows(r, piv);
        // eliminate column c in all other rows
        for (int i = 0; i < rows; ++i) {
            if (i != r && M.get(i, c))
                M.xor_rows(i, r);
        }
        pivots.push_back(c);
        ++r;
    }
    return {std::move(M), std::move(pivots)};
}

int gf2_rank(const GF2Matrix& M) {
    return (int)gf2_rref(M).pivots.size();
}

// RREF visiting columns in a custom order (for randomized distance).
// Returns only the r reduced (non-zero) rows.
//
// The elimination is the Method of the Four Russians (issue #7452): pivots
// are taken RREF_BLOCK at a time, in the column order given, and every other
// row is cleared at those pivot columns with one table lookup and one XOR
// instead of one XOR per pivot. The pivot set and the result are the ones
// column-by-column elimination produces: a column is a pivot iff some row
// not yet chosen has a 1 there after reduction by every pivot before it,
// which depends only on the row space, and the reduced row echelon form of
// a matrix for a fixed pivot order is unique. Pivot row i is the row for the
// i-th pivot column, as before, so weights and witnesses read off the rows
// are identical to the earlier implementation's for the same permutation.
//
// Per block: the pivots are found by scanning the rows below the ones
// already chosen, testing each row's bit at the candidate column after
// reduction by the block's earlier pivots (a parity over at most k bits,
// no row is touched until it is chosen); the chosen rows are reduced
// against each other; a Gray-code table of the 2^k combinations of the k
// pivot rows is built; then every other row looks up the combination its
// bits at the k pivot columns select and XORs it in once.
//
// The block size k grows with the row count: building the table costs
// 2^k row-XORs per block and the sweep saves about one row-XOR per row per
// pivot, so k is worth raising only while 2^k stays well under the row
// count. Measured single-threaded on the board's entries (trials per
// second against the column-by-column loop): kernel of 10 rows 1.3x at
// k = 2, 42 rows 1.6x at k = 3, 78 rows 1.8x at k = 4, 162 rows 2.3x at
// k = 5, 322 and 347 rows 2.7x and 3.8x at k = 6; the best k at each size
// is within 2% of this rule, and k = 8 everywhere halves the speed of the
// smallest codes.
static constexpr int RREF_BLOCK_MAX = 6;

static int rref_block_size(int rows) {
    int bits = 0;
    for (int v = rows; v > 0; v >>= 1) ++bits;  // bit length of rows
    return std::max(2, std::min(RREF_BLOCK_MAX, bits - 3));
}

GF2Matrix rref_perm(GF2Matrix M, const std::vector<int>& perm) {
    const int rows = M.rows_, wpr = M.wpr_;
    if (rows == 0 || wpr == 0) return M;
    uint64_t* data = M.data_.data();
    auto row = [&](int i) { return data + (size_t)i * wpr; };

    const int RREF_BLOCK = rref_block_size(rows);
    std::vector<uint64_t> table((size_t)(1u << RREF_BLOCK) * wpr, 0ULL);
    int bw[RREF_BLOCK_MAX], bs[RREF_BLOCK_MAX];  // word and shift of each block pivot column
    const size_t ncols = perm.size();
    size_t ci = 0;
    int r = 0;
    while (r < rows && ci < ncols) {
        // ---- choose up to RREF_BLOCK pivots into rows r .. r+kb-1 ----
        int kb = 0;
        while (kb < RREF_BLOCK && r + kb < rows && ci < ncols) {
            const int c = perm[ci++];
            const int w = c >> 6, sh = c & 63;
            // bit of each block pivot row at the candidate column
            uint64_t pbits = 0;
            for (int j = 0; j < kb; ++j)
                pbits |= ((row(r + j)[w] >> sh) & 1) << j;
            int piv = -1;
            uint64_t pidx = 0;
            for (int i = r + kb; i < rows; ++i) {
                const uint64_t* ri = row(i);
                uint64_t idx = 0;
                for (int j = 0; j < kb; ++j)
                    idx |= ((ri[bw[j]] >> bs[j]) & 1) << j;
                // the row's bit at c once reduced by the block's pivots
                const uint64_t eff = ((ri[w] >> sh) & 1) ^ (__builtin_popcountll(idx & pbits) & 1);
                if (eff) { piv = i; pidx = idx; break; }
            }
            if (piv < 0) continue;  // dependent column, as before
            // reduce the chosen row by the block's pivots, move it into place
            {
                uint64_t* rp = row(piv);
                for (int j = 0; j < kb; ++j)
                    if ((pidx >> j) & 1) {
                        const uint64_t* pj = row(r + j);
                        for (int k = 0; k < wpr; ++k) rp[k] ^= pj[k];
                    }
            }
            if (piv != r + kb) M.swap_rows(r + kb, piv);
            // clear the new pivot column in the block's earlier pivots
            {
                const uint64_t* pn = row(r + kb);
                for (int j = 0; j < kb; ++j) {
                    uint64_t* pj = row(r + j);
                    if ((pj[w] >> sh) & 1)
                        for (int k = 0; k < wpr; ++k) pj[k] ^= pn[k];
                }
            }
            bw[kb] = w; bs[kb] = sh;
            ++kb;
        }
        if (kb == 0) break;  // no pivot left in any remaining column

        // ---- Gray-code table of the 2^kb combinations of the pivot rows ----
        // (entry 0 is the zero row and is never written; every other entry
        // is rebuilt from an earlier one)
        for (uint64_t g = 1; g < ((uint64_t)1 << kb); ++g) {
            const int j = __builtin_ctzll(g);
            const uint64_t* prev = &table[(size_t)(g ^ ((uint64_t)1 << j)) * wpr];
            const uint64_t* pj = row(r + j);
            uint64_t* out = &table[(size_t)g * wpr];
            for (int k = 0; k < wpr; ++k) out[k] = prev[k] ^ pj[k];
        }

        // ---- clear the block's pivot columns in every other row ----
        for (int i = 0; i < rows; ++i) {
            if (i >= r && i < r + kb) continue;
            uint64_t* ri = row(i);
            uint64_t idx = 0;
            for (int j = 0; j < kb; ++j)
                idx |= ((ri[bw[j]] >> bs[j]) & 1) << j;
            const uint64_t* t = &table[(size_t)idx * wpr];
            for (int k = 0; k < wpr; ++k) ri[k] ^= t[k];
        }
        r += kb;
    }
    if (r == rows) return M;  // full row rank: every row is a reduced row
    return M.first_n_rows(r);
}


// =====================================================================
//  GF(2) kernel basis  (right nullspace)
// =====================================================================

GF2Matrix kernel_basis(const GF2Matrix& H) {
    auto [R, piv] = gf2_rref(H);
    int n = H.cols_;
    int rank = (int)piv.size();

    // identify free (non-pivot) columns
    std::vector<bool> is_pivot(n, false);
    for (int p : piv) is_pivot[p] = true;
    std::vector<int> free_cols;
    for (int c = 0; c < n; ++c)
        if (!is_pivot[c]) free_cols.push_back(c);

    int k = (int)free_cols.size();
    if (k == 0) return GF2Matrix(0, n);

    GF2Matrix B(k, n);
    for (int idx = 0; idx < k; ++idx) {
        B.set(idx, free_cols[idx], true);  // unit vector on free column
        for (int i = 0; i < rank; ++i) {
            if (R.get(i, free_cols[idx]))
                B.set(idx, piv[i], true);  // back-substitution
        }
    }
    return B;
}


// =====================================================================
//  Logical basis: ker(HX) reduced modulo rowspace(HZ)
// =====================================================================

GF2Matrix logical_basis(const GF2Matrix& HX, const GF2Matrix& HZ) {
    // Get RREF of HZ (the stabilizer space to reduce modulo)
    auto [SZ_full, piv_z] = gf2_rref(HZ);
    int rank = (int)piv_z.size();
    GF2Matrix SZ = SZ_full.first_n_rows(rank);
    std::vector<int> piv = piv_z;

    // Get kernel of HX
    GF2Matrix K = kernel_basis(HX);
    int wpr = K.wpr_;

    // Collect independent logical representatives
    std::vector<std::vector<uint64_t>> logicals;

    for (int ki = 0; ki < K.rows_; ++ki) {
        // copy kernel vector
        std::vector<uint64_t> v(wpr);
        const uint64_t* src = K.row_ptr(ki);
        for (int w = 0; w < wpr; ++w) v[w] = src[w];

        // reduce modulo current SZ
        for (int i = 0; i < rank; ++i) {
            int p = piv[i];
            if ((v[p / 64] >> (p % 64)) & 1) {
                const uint64_t* sz_row = SZ.row_ptr(i);
                for (int w = 0; w < wpr; ++w) v[w] ^= sz_row[w];
            }
        }

        // check if nonzero
        bool nonzero = false;
        for (int w = 0; w < wpr; ++w)
            if (v[w]) { nonzero = true; break; }
        if (!nonzero) continue;

        logicals.push_back(v);

        // extend SZ with this logical and re-RREF to maintain reduced form
        GF2Matrix new_SZ(rank + 1, SZ.cols_);
        for (int r = 0; r < rank; ++r) new_SZ.copy_row_from(r, SZ, r);
        uint64_t* nr = new_SZ.row_ptr(rank);
        for (int w = 0; w < wpr; ++w) nr[w] = v[w];

        auto [rref_new, piv_new] = gf2_rref(new_SZ);
        rank = (int)piv_new.size();
        SZ = rref_new.first_n_rows(rank);
        piv = std::move(piv_new);
    }

    // pack logicals into a GF2Matrix
    int n = HX.cols_;
    int nlog = (int)logicals.size();
    GF2Matrix result(nlog, n);
    for (int i = 0; i < nlog; ++i) {
        uint64_t* dst = result.row_ptr(i);
        for (int w = 0; w < wpr; ++w) dst[w] = logicals[i][w];
    }
    return result;
}


// =====================================================================
//  xoshiro256** RNG  (fast, statistically excellent)
// =====================================================================

class Xoshiro256 {
    uint64_t s[4];

    static uint64_t splitmix64(uint64_t& x) {
        uint64_t z = (x += 0x9e3779b97f4a7c15ULL);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
        z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
        return z ^ (z >> 31);
    }
    static uint64_t rotl(uint64_t x, int k) {
        return (x << k) | (x >> (64 - k));
    }

public:
    explicit Xoshiro256(uint64_t seed) {
        s[0] = splitmix64(seed);
        s[1] = splitmix64(seed);
        s[2] = splitmix64(seed);
        s[3] = splitmix64(seed);
    }

    uint64_t next() {
        uint64_t result = rotl(s[1] * 5, 7) * 9;
        uint64_t t = s[1] << 17;
        s[2] ^= s[0]; s[3] ^= s[1]; s[1] ^= s[2]; s[0] ^= s[3];
        s[2] ^= t; s[3] = rotl(s[3], 45);
        return result;
    }

    // Fisher-Yates shuffle with unbiased bounded sampling
    void shuffle(std::vector<int>& v) {
        for (int i = (int)v.size() - 1; i > 0; --i) {
            uint64_t bound = (uint64_t)(i + 1);
            // rejection sampling to avoid modulo bias
            uint64_t threshold = (-bound) % bound;
            uint64_t r;
            do { r = next(); } while (r < threshold);
            int j = (int)(r % bound);
            std::swap(v[i], v[j]);
        }
    }
};


// =====================================================================
//  GF(2) inner product parity  (used for nontriviality checks)
// =====================================================================

// Returns true if row i of A anticommutes with ANY row of B
// i.e. exists j: popcount(A[i] & B[j]) is odd
static bool row_anticommutes_any(const uint64_t* a, const GF2Matrix& B, int wpr) {
    for (int j = 0; j < B.rows_; ++j) {
        const uint64_t* b = B.row_ptr(j);
        uint64_t acc = 0;
        for (int w = 0; w < wpr; ++w) acc ^= a[w] & b[w];
        // popcount(XOR-accumulated AND) gives parity of total inner product
        if (__builtin_popcountll(acc) & 1)
            return true;
    }
    return false;
}


// =====================================================================
//  min_logical_weight_rand  (the #1 hot function)
// =====================================================================

// Core trials loop with PRECOMPUTED kernel K and logical basis LZ. Hoisting the
// (relatively expensive) basis computations out lets them be shared read-only
// across threads -- rref_perm copies its argument, so K/LZ are never mutated.
// If wit_out is non-null, the bit-packed support of the best logical found is
// copied into it (empty if none found).
static int min_logical_weight_rand_core(
    int n, const GF2Matrix& K, const GF2Matrix& LZ,
    int trials, uint64_t seed, int pair_depth,
    std::vector<uint64_t>* wit_out = nullptr,
    int stop_below = 0, std::atomic<bool>* stop_flag = nullptr)
{
    if (wit_out) wit_out->clear();
    if (K.rows_ == 0 || LZ.rows_ == 0)
        return n + 1;  // no logicals → infinite distance sentinel

    Xoshiro256 rng(seed);
    int best = n + 1;

    std::vector<int> perm(n);
    std::iota(perm.begin(), perm.end(), 0);
    std::vector<int> weights;
    std::vector<int> idx;

    for (int trial = 0; trial < trials; ++trial) {
        if (stop_flag && stop_flag->load(std::memory_order_relaxed)) break;
        rng.shuffle(perm);
        GF2Matrix red = rref_perm(K, perm);

        int nred = red.rows_;
        int wpr = std::min(red.wpr_, LZ.wpr_);

        // ---- single-row candidates ----
        // Compute weights and nontriviality for each reduced row
        weights.resize(nred);
        for (int i = 0; i < nred; ++i)
            weights[i] = red.row_weight(i);

        for (int i = 0; i < nred; ++i) {
            if (weights[i] > 0 && weights[i] < best) {
                if (row_anticommutes_any(red.row_ptr(i), LZ, wpr)) {
                    best = weights[i];
                    if (wit_out)
                        wit_out->assign(red.row_ptr(i), red.row_ptr(i) + red.wpr_);
                }
            }
        }
        if (stop_below > 0 && best < stop_below) {
            if (stop_flag) stop_flag->store(true, std::memory_order_relaxed);
            break;
        }

        // ---- pairwise candidates (lightest pair_depth rows) ----
        if (pair_depth > 1 && nred >= 2) {
            int pd = std::min(pair_depth, nred);

            // indices of the pd lightest rows (partial sort)
            idx.resize(nred);
            std::iota(idx.begin(), idx.end(), 0);
            std::partial_sort(idx.begin(), idx.begin() + pd, idx.end(),
                [&](int a, int b) { return weights[a] < weights[b]; });

            for (int ii = 0; ii < pd; ++ii) {
                int a = idx[ii];
                const uint64_t* ra = red.row_ptr(a);
                for (int jj = ii + 1; jj < pd; ++jj) {
                    int b = idx[jj];
                    const uint64_t* rb = red.row_ptr(b);

                    // weight of a XOR b
                    int pw = 0;
                    for (int w = 0; w < red.wpr_; ++w)
                        pw += __builtin_popcountll(ra[w] ^ rb[w]);
                    if (pw <= 0 || pw >= best) continue;

                    // nontriviality: (a XOR b) · lz mod 2 for some lz
                    bool nontrivial = false;
                    for (int lz = 0; lz < LZ.rows_; ++lz) {
                        const uint64_t* lzr = LZ.row_ptr(lz);
                        uint64_t acc = 0;
                        for (int w = 0; w < wpr; ++w)
                            acc ^= (ra[w] ^ rb[w]) & lzr[w];
                        if (__builtin_popcountll(acc) & 1) {
                            nontrivial = true;
                            break;
                        }
                    }
                    if (nontrivial) {
                        best = pw;
                        if (wit_out) {
                            wit_out->resize(red.wpr_);
                            for (int w = 0; w < red.wpr_; ++w)
                                (*wit_out)[w] = ra[w] ^ rb[w];
                        }
                    }
                }
            }
        }
        if (stop_below > 0 && best < stop_below) {
            if (stop_flag) stop_flag->store(true, std::memory_order_relaxed);
            break;
        }
    }
    return best;
}

// Single-call wrapper: compute the bases then run the core.
static int min_logical_weight_rand_internal(
    const GF2Matrix& HX, const GF2Matrix& HZ,
    int trials, uint64_t seed, int pair_depth)
{
    GF2Matrix K = kernel_basis(HZ);
    GF2Matrix LZ = logical_basis(HX, HZ);
    return min_logical_weight_rand_core(HX.cols_, K, LZ, trials, seed, pair_depth);
}


// =====================================================================
//  Public C++ API
// =====================================================================

int distance_rand_cpp(const GF2Matrix& HX, const GF2Matrix& HZ,
                      int trials, uint64_t seed, int pair_depth) {
    int dx = min_logical_weight_rand_internal(HX, HZ, trials, seed, pair_depth);
    int dz = min_logical_weight_rand_internal(HZ, HX, trials, seed, pair_depth);
    return std::min(dx, dz);
}

// Threaded variant: trials are split across `n_threads` std::threads per side,
// each with a decorrelated seed; the minimum over independent trials is taken.
// min_logical_weight_rand_internal is self-contained (const inputs, local RNG and
// scratch), so this is a pure read-only fan-out -- no locks needed.
int distance_rand_parallel_cpp(const GF2Matrix& HX, const GF2Matrix& HZ,
                               int trials, uint64_t seed, int pair_depth,
                               int n_threads) {
    if (n_threads < 1) n_threads = 1;
    auto run_side = [&](const GF2Matrix& A, const GF2Matrix& B) -> int {
        int n = A.cols_;
        GF2Matrix K = kernel_basis(B);        // hoisted: computed once, not per thread
        GF2Matrix LZ = logical_basis(A, B);   // shared read-only (rref_perm copies)
        int per = (trials + n_threads - 1) / n_threads;
        std::vector<int> results(n_threads, n + 1);
        std::vector<std::thread> pool;
        pool.reserve(n_threads);
        for (int t = 0; t < n_threads; ++t) {
            uint64_t s = seed + 0x9e3779b97f4a7c15ULL * (uint64_t)(t + 1);
            pool.emplace_back([&, t, s]() {
                results[t] = min_logical_weight_rand_core(n, K, LZ, per, s, pair_depth);
            });
        }
        for (auto& th : pool) th.join();
        int m = n + 1;
        for (int r : results) m = std::min(m, r);
        return m;
    };
    int dx = run_side(HX, HZ);
    int dz = run_side(HZ, HX);
    return std::min(dx, dz);
}

// Witness-returning threaded variant. Same search as distance_rand_parallel_cpp,
// but each thread also records the support of its best logical; the global best
// is returned as (weight, side, packed support words, n). side: 0 = X, 1 = Z,
// -1 = nothing found.
struct WitnessResult {
    int weight;
    int side;
    std::vector<uint64_t> witness;  // wpr words, empty if side < 0
    int n;
};

WitnessResult distance_rand_witness_cpp(const GF2Matrix& HX, const GF2Matrix& HZ,
                                        int trials, uint64_t seed, int pair_depth,
                                        int n_threads, int stop_below = 0) {
    if (n_threads < 1) n_threads = 1;
    int n = HX.cols_;
    auto run_side = [&](const GF2Matrix& A, const GF2Matrix& B,
                        std::vector<uint64_t>& wit) -> int {
        GF2Matrix K = kernel_basis(B);
        GF2Matrix LZ = logical_basis(A, B);
        int per = (trials + n_threads - 1) / n_threads;
        std::vector<int> results(n_threads, n + 1);
        std::vector<std::vector<uint64_t>> wits(n_threads);
        std::atomic<bool> stop_flag{false};
        std::vector<std::thread> pool;
        pool.reserve(n_threads);
        for (int t = 0; t < n_threads; ++t) {
            uint64_t s = seed + 0x9e3779b97f4a7c15ULL * (uint64_t)(t + 1);
            pool.emplace_back([&, t, s]() {
                results[t] = min_logical_weight_rand_core(
                    n, K, LZ, per, s, pair_depth, &wits[t],
                    stop_below, stop_below > 0 ? &stop_flag : nullptr);
            });
        }
        for (auto& th : pool) th.join();
        int m = n + 1;
        for (int t = 0; t < n_threads; ++t)
            if (results[t] < m) { m = results[t]; wit = wits[t]; }
        return m;
    };
    std::vector<uint64_t> witX, witZ;
    int dx = run_side(HX, HZ, witX);
    int dz = (stop_below > 0 && dx < stop_below) ? (n + 1) : run_side(HZ, HX, witZ);
    WitnessResult res;
    res.n = n;
    if (dx <= dz && dx <= n) { res.weight = dx; res.side = 0; res.witness = witX; }
    else if (dz <= n)        { res.weight = dz; res.side = 1; res.witness = witZ; }
    else                     { res.weight = n + 1; res.side = -1; }
    return res;
}

// Circuit-tier (DEM) variant, RFC 0001 issue #505: min |e| with H e = 0 and
// L e != 0, where H is a detector error model's detectors-by-mechanisms
// parity-check matrix (r x m) and L its observables-by-mechanisms matrix.
//
// The search is Prange's information-set search run on H ITSELF, not on a
// basis of its kernel (issue #2797). A random column order is eliminated on
// the r x m check matrix, which costs ~r^2 m / 64 word operations; the pivot
// columns P and the free columns F of that reduction give the systematic
// kernel basis { e_j + sum_{i : R[i][j]} e_{P[i]} : j in F } without ever
// forming it: basis vector j weighs 1 + (column weight of R at j) and flips
// the observables L[:, j] + sum_i R[i][j] L[:, P[i]]. These are exactly the
// candidates rref_perm(K, perm) produced on the kernel basis K -- one unit on
// an information set of ker H, the rest on the r dependent columns -- so the
// bound found is the same kind of bound; what changes is the price. The
// kernel basis of a memory DEM has m - r rows, and r is a few percent of m,
// so reducing it cost ~m^3 per trial (2e-13 m^3 s measured 2026-08-21: 3.1 s
// at m = 25,000) where reducing H costs ~r^2 m. The pair step sums the
// pair_depth lightest basis vectors two at a time, as on the code tier.
struct DemLcols {
    int wobs;                            // words per observable signature
    std::vector<uint64_t> col;           // m * wobs: L[:, c] as a bitset
};

static DemLcols dem_pack_lcols(const GF2Matrix& L) {
    DemLcols out;
    out.wobs = std::max(1, (L.rows_ + 63) / 64);
    out.col.assign((size_t)L.cols_ * out.wobs, 0);
    for (int o = 0; o < L.rows_; ++o) {
        const uint64_t* row = L.row_ptr(o);
        for (int c = 0; c < L.cols_; ++c)
            if ((row[c / 64] >> (c % 64)) & 1)
                out.col[(size_t)c * out.wobs + o / 64] |= uint64_t(1) << (o % 64);
    }
    return out;
}

static int dem_rand_core(const GF2Matrix& H, const DemLcols& Lc,
                         int trials, uint64_t seed, int pair_depth,
                         std::vector<uint64_t>* wit_out)
{
    if (wit_out) wit_out->clear();
    const int m = H.cols_, rows = H.rows_, wpr = H.wpr_, wobs = Lc.wobs;
    int best = m + 1;
    if (m == 0) return best;

    Xoshiro256 rng(seed);
    std::vector<int> perm(m);
    std::iota(perm.begin(), perm.end(), 0);
    std::vector<int> pivcol(rows);
    std::vector<char> is_pivot(m);
    std::vector<int> colcount(m);
    std::vector<uint64_t> sig((size_t)m * wobs);
    std::vector<uint64_t> lpiv((size_t)rows * wobs);

    auto sig_nonzero = [&](int c) {
        for (int w = 0; w < wobs; ++w) if (sig[(size_t)c * wobs + w]) return true;
        return false;
    };

    for (int trial = 0; trial < trials; ++trial) {
        rng.shuffle(perm);
        GF2Matrix M = H;                         // reduced in place, per trial
        int rank = 0;
        std::fill(is_pivot.begin(), is_pivot.end(), 0);
        for (int col : perm) {
            if (rank == rows) break;
            int piv = -1;
            for (int i = rank; i < rows; ++i)
                if (M.get(i, col)) { piv = i; break; }
            if (piv < 0) continue;
            if (piv != rank) M.swap_rows(rank, piv);
            for (int i = 0; i < rows; ++i)
                if (i != rank && M.get(i, col)) M.xor_rows(i, rank);
            pivcol[rank] = col;
            is_pivot[col] = 1;
            ++rank;
        }
        for (int i = 0; i < rank; ++i)
            for (int w = 0; w < wobs; ++w)
                lpiv[(size_t)i * wobs + w] = Lc.col[(size_t)pivcol[i] * wobs + w];

        // column weights and observable signatures of the systematic basis
        std::fill(colcount.begin(), colcount.end(), 0);
        std::fill(sig.begin(), sig.end(), 0);
        for (int i = 0; i < rank; ++i) {
            const uint64_t* row = M.row_ptr(i);
            for (int w = 0; w < wpr; ++w) {
                uint64_t word = row[w];
                while (word) {
                    int bit = __builtin_ctzll(word);
                    word &= word - 1;
                    int c = w * 64 + bit;
                    if (c >= m || is_pivot[c]) continue;
                    colcount[c] += 1;
                    for (int q = 0; q < wobs; ++q)
                        sig[(size_t)c * wobs + q] ^= lpiv[(size_t)i * wobs + q];
                }
            }
        }
        for (int c = 0; c < m; ++c)
            if (!is_pivot[c])
                for (int w = 0; w < wobs; ++w)
                    sig[(size_t)c * wobs + w] ^= Lc.col[(size_t)c * wobs + w];

        // ---- single-vector candidates ----
        int best_a = -1, best_b = -1;            // this trial's improvement
        for (int c = 0; c < m; ++c) {
            if (is_pivot[c]) continue;
            int w = 1 + colcount[c];
            if (w < best && sig_nonzero(c)) { best = w; best_a = c; best_b = -1; }
        }

        // ---- pairwise candidates (lightest pair_depth basis vectors) ----
        if (pair_depth > 1) {
            std::vector<int> freecols;
            freecols.reserve(m - rank);
            for (int c = 0; c < m; ++c) if (!is_pivot[c]) freecols.push_back(c);
            int pd = std::min<int>(pair_depth, (int)freecols.size());
            if (pd >= 2) {
                std::partial_sort(freecols.begin(), freecols.begin() + pd, freecols.end(),
                    [&](int a, int b) { return colcount[a] < colcount[b]; });
                int wr = (rank + 63) / 64;
                std::vector<std::vector<uint64_t>> colbits(pd, std::vector<uint64_t>(std::max(wr, 1), 0));
                for (int i = 0; i < rank; ++i)
                    for (int jj = 0; jj < pd; ++jj)
                        if (M.get(i, freecols[jj]))
                            colbits[jj][i / 64] |= uint64_t(1) << (i % 64);
                for (int ii = 0; ii < pd; ++ii) {
                    for (int jj = ii + 1; jj < pd; ++jj) {
                        int pw = 2;
                        for (int w = 0; w < wr; ++w)
                            pw += __builtin_popcountll(colbits[ii][w] ^ colbits[jj][w]);
                        if (pw >= best) continue;
                        bool nontrivial = false;
                        for (int q = 0; q < wobs; ++q)
                            if (sig[(size_t)freecols[ii] * wobs + q] ^
                                sig[(size_t)freecols[jj] * wobs + q]) { nontrivial = true; break; }
                        if (nontrivial) { best = pw; best_a = freecols[ii]; best_b = freecols[jj]; }
                    }
                }
            }
        }

        if (wit_out && best_a >= 0) {            // materialize this trial's best
            wit_out->assign(wpr, 0);
            auto setbit = [&](int c) { (*wit_out)[c / 64] ^= uint64_t(1) << (c % 64); };
            setbit(best_a);
            if (best_b >= 0) setbit(best_b);
            for (int i = 0; i < rank; ++i) {
                bool on = M.get(i, best_a);
                if (best_b >= 0) on ^= M.get(i, best_b);
                if (on) setbit(pivcol[i]);
            }
        }
    }
    return best;
}

WitnessResult dem_rand_witness_cpp(const GF2Matrix& H, const GF2Matrix& L,
                                   int trials, uint64_t seed, int pair_depth,
                                   int n_threads) {
    if (n_threads < 1) n_threads = 1;
    int m = H.cols_;
    WitnessResult res;
    res.n = m;
    res.weight = m + 1;
    res.side = -1;
    if (L.rows_ == 0) return res;
    DemLcols Lc = dem_pack_lcols(L);           // hoisted: once, shared read-only
    int per = (trials + n_threads - 1) / n_threads;
    std::vector<int> results(n_threads, m + 1);
    std::vector<std::vector<uint64_t>> wits(n_threads);
    std::vector<std::thread> pool;
    pool.reserve(n_threads);
    for (int t = 0; t < n_threads; ++t) {
        uint64_t s = seed + 0x9e3779b97f4a7c15ULL * (uint64_t)(t + 1);
        pool.emplace_back([&, t, s]() {
            results[t] = dem_rand_core(H, Lc, per, s, pair_depth, &wits[t]);
        });
    }
    for (auto& th : pool) th.join();
    for (int t = 0; t < n_threads; ++t)
        if (results[t] < res.weight) {
            res.weight = results[t];
            res.side = 0;
            res.witness = wits[t];
        }
    return res;
}


// =====================================================================
//  Circulant generalized-bicycle structure (issue #942)
// =====================================================================
//
// A generalized bicycle code has H_X = [A | B], H_Z = [B^T | A^T] with A, B
// commuting circulants over F_2[x]/(x^L - 1). That structure leaks distance:
// a logical whose support lies entirely in ONE block is constrained only by
// that block, so hunting it means searching the kernel of a single L x L
// circulant instead of the whole n-column kernel. On the reported [[682,172]]
// entry that is 96 dimensions instead of 427, which is why a few minutes of
// this finds what 2,000,000 general trials missed.
//
// The structure is DETECTED from H, never taken from the submission's
// self-declared `family` tag: the tag is unverifiable and a mislabelled or
// untagged entry must not escape the stronger search. Detection is exact --
// every row of each half must be the cyclic shift of its first row -- so a
// non-circulant code simply falls through to the general search unharmed.

// Returns the circulant block size L if H_X is [circ(a) | circ(b)], else 0.
static int circulant_block_size(const GF2Matrix& HX) {
    int n = HX.cols_, rows = HX.rows_;
    if (n <= 0 || n % 2 != 0) return 0;
    int L = n / 2;
    if (rows != L || L == 0) return 0;
    for (int half = 0; half < 2; ++half) {
        int off = half * L;
        for (int i = 1; i < L; ++i) {
            for (int c = 0; c < L; ++c) {
                int src = c - i;
                src %= L;
                if (src < 0) src += L;
                if (HX.get(i, off + c) != HX.get(0, off + src))
                    return 0;
            }
        }
    }
    return L;
}

// Kernel vectors of H that are supported ONLY on columns [off, off+L).
// Rows are returned embedded in the full n columns, so they drop straight into
// the existing search core and the existing nontriviality test.
static GF2Matrix single_block_kernel(const GF2Matrix& H, int off, int L, int n) {
    GF2Matrix blk(H.rows_, L);
    for (int r = 0; r < H.rows_; ++r)
        for (int c = 0; c < L; ++c)
            if (H.get(r, off + c)) blk.set(r, c, true);
    GF2Matrix kb = kernel_basis(blk);
    GF2Matrix out(kb.rows_, n);
    for (int r = 0; r < kb.rows_; ++r)
        for (int c = 0; c < L; ++c)
            if (kb.get(r, c)) out.set(r, off + c, true);
    return out;
}

struct CirculantResult {
    int weight;
    int side;                       // 0 = X, 1 = Z, -1 = nothing found
    std::vector<uint64_t> witness;
    int n;
    int block_size;                 // 0 when the code is not a circulant GB
};

// Single-block search on both sides and both blocks. Reuses the SAME trial
// core as the general search -- only the kernel handed to it is restricted --
// so the nontriviality test and the witness contract are unchanged.
CirculantResult circulant_gb_witness_cpp(const GF2Matrix& HX, const GF2Matrix& HZ,
                                         int trials, uint64_t seed, int pair_depth,
                                         int n_threads) {
    CirculantResult res;
    res.n = HX.cols_;
    res.weight = res.n + 1;
    res.side = -1;
    res.block_size = 0;

    int L = circulant_block_size(HX);
    if (L == 0) return res;                 // not circulant: nothing searched
    res.block_size = L;
    if (n_threads < 1) n_threads = 1;
    int n = res.n;

    // side 0 (X-type): lives in ker(H_Z); side 1 (Z-type): lives in ker(H_X).
    auto run_side = [&](const GF2Matrix& A, const GF2Matrix& B,
                        std::vector<uint64_t>& wit) -> int {
        GF2Matrix LZ = logical_basis(A, B);
        int best = n + 1;
        for (int half = 0; half < 2; ++half) {
            GF2Matrix K = single_block_kernel(B, half * L, L, n);
            if (K.rows_ == 0) continue;
            int per = (trials + n_threads - 1) / n_threads;
            std::vector<int> results(n_threads, n + 1);
            std::vector<std::vector<uint64_t>> wits(n_threads);
            std::vector<std::thread> pool;
            pool.reserve(n_threads);
            for (int t = 0; t < n_threads; ++t) {
                uint64_t s = seed + 0x9e3779b97f4a7c15ULL * (uint64_t)(t + 1)
                                  + 0x2545f4914f6cdd1dULL * (uint64_t)(half + 1);
                pool.emplace_back([&, t, s]() {
                    results[t] = min_logical_weight_rand_core(n, K, LZ, per, s,
                                                              pair_depth, &wits[t]);
                });
            }
            for (auto& th : pool) th.join();
            for (int t = 0; t < n_threads; ++t)
                if (results[t] < best) { best = results[t]; wit = wits[t]; }
        }
        return best;
    };

    std::vector<uint64_t> witX, witZ;
    int dx = run_side(HX, HZ, witX);
    int dz = run_side(HZ, HX, witZ);
    if (dx <= dz && dx <= n)      { res.weight = dx; res.side = 0; res.witness = witX; }
    else if (dz <= n)             { res.weight = dz; res.side = 1; res.witness = witZ; }
    return res;
}


// =====================================================================
//  Orbit-fold witness (audit of 2026-10-08; heuristic_distance.orbit_fold_*)
// =====================================================================
//
// The python side folds a code onto the orbits of a symmetry: F = H_opp P is
// the constraint on orbit coordinates, Lf = L P the anticommutation rows, and
// weights[j] = |orbit j| so that the weight of a folded vector is the Hamming
// weight of its lift. This routine is the RIS loop on that small folded code
// -- the same trials as min_logical_weight_rand_core, scored by the WEIGHTED
// column sum instead of popcount -- plus exhaustion when the folded kernel is
// small enough that enumeration is cheaper and exact within the ansatz. For a
// Pauli fold (pauli_c > 0) the columns are (x | z) over pauli_c orbits and a
// column pair counts once (a Y is one qubit).
//
// Returns the weight and the folded support; the python caller lifts it and
// re-validates on the full matrices before anything counts, exactly as for
// every other accelerator proposal.

static int weighted_row_weight(const uint64_t* row, int wpr, const std::vector<int>& wts,
                               int pauli_c, uint64_t* scratch) {
    int cols = (int)wts.size();
    if (pauli_c > 0) {
        // OR the z half onto the x half: bit j (j < pauli_c) set iff x_j or z_j
        int wx = (pauli_c + 63) / 64;
        for (int w = 0; w < wx; ++w) scratch[w] = 0;
        for (int w = 0; w < wpr; ++w) {
            uint64_t word = row[w];
            while (word) {
                int b = __builtin_ctzll(word);
                word &= word - 1;
                int j = w * 64 + b;
                if (j >= 2 * pauli_c) continue;
                int q = (j < pauli_c) ? j : j - pauli_c;
                scratch[q / 64] |= uint64_t(1) << (q % 64);
            }
        }
        int total = 0;
        for (int w = 0; w < wx; ++w) {
            uint64_t word = scratch[w];
            while (word) {
                int b = __builtin_ctzll(word);
                word &= word - 1;
                total += wts[w * 64 + b];
            }
        }
        return total;
    }
    int total = 0;
    for (int w = 0; w < wpr; ++w) {
        uint64_t word = row[w];
        while (word) {
            int b = __builtin_ctzll(word);
            word &= word - 1;
            int j = w * 64 + b;
            if (j < cols) total += wts[j];
        }
    }
    return total;
}

static int fold_rand_core(const GF2Matrix& K, const GF2Matrix& Lf,
                          const std::vector<int>& wts, int pauli_c,
                          int trials, uint64_t seed, int pair_depth,
                          std::vector<uint64_t>* wit_out,
                          int stop_below = 0, std::atomic<bool>* stop_flag = nullptr) {
    wit_out->clear();
    int cols = K.cols_;
    const int INF = 1 << 30;
    if (K.rows_ == 0 || Lf.rows_ == 0) return INF;
    int best = INF;
    int wpr = std::min(K.wpr_, Lf.wpr_);
    std::vector<uint64_t> scratch(K.wpr_ + 1), tmp(K.wpr_);
    auto consider = [&](const uint64_t* row) {
        int w = weighted_row_weight(row, K.wpr_, wts, pauli_c, scratch.data());
        if (w <= 0 || w >= best) return;
        if (row_anticommutes_any(row, Lf, wpr)) {
            best = w;
            wit_out->assign(row, row + K.wpr_);
        }
    };
    Xoshiro256 rng(seed);
    std::vector<int> perm(cols);
    std::iota(perm.begin(), perm.end(), 0);
    std::vector<int> weights;
    std::vector<int> idx;
    for (int trial = 0; trial < trials; ++trial) {
        if (stop_flag && stop_flag->load(std::memory_order_relaxed)) break;
        rng.shuffle(perm);
        GF2Matrix red = rref_perm(K, perm);
        int nred = red.rows_;
        weights.resize(nred);
        for (int i = 0; i < nred; ++i) {
            weights[i] = weighted_row_weight(red.row_ptr(i), red.wpr_, wts, pauli_c,
                                             scratch.data());
            consider(red.row_ptr(i));
        }
        if (stop_below > 0 && best < stop_below) {
            if (stop_flag) stop_flag->store(true, std::memory_order_relaxed);
            break;
        }
        if (pair_depth > 1 && nred >= 2) {
            int pd = std::min(pair_depth, nred);
            idx.resize(nred);
            std::iota(idx.begin(), idx.end(), 0);
            std::partial_sort(idx.begin(), idx.begin() + pd, idx.end(),
                [&](int a, int b) { return weights[a] < weights[b]; });
            for (int ii = 0; ii < pd; ++ii)
                for (int jj = ii + 1; jj < pd; ++jj) {
                    const uint64_t* ra = red.row_ptr(idx[ii]);
                    const uint64_t* rb = red.row_ptr(idx[jj]);
                    for (int w = 0; w < red.wpr_; ++w) tmp[w] = ra[w] ^ rb[w];
                    consider(tmp.data());
                }
        }
        if (stop_below > 0 && best < stop_below) {
            if (stop_flag) stop_flag->store(true, std::memory_order_relaxed);
            break;
        }
    }
    return best;
}

// Exhaustive pass over a small folded kernel (Gray-code walk, one row XOR per
// step): exact minimum within the ansatz, 2^dim - 1 candidates.
static int fold_exhaustive(const GF2Matrix& K, const GF2Matrix& Lf,
                           const std::vector<int>& wts, int pauli_c,
                           std::vector<uint64_t>* wit_out) {
    wit_out->clear();
    const int INF = 1 << 30;
    int dim = K.rows_;
    if (dim == 0 || Lf.rows_ == 0) return INF;
    int best = INF;
    int wpr = std::min(K.wpr_, Lf.wpr_);
    std::vector<uint64_t> cur(K.wpr_, 0), scratch(K.wpr_ + 1);
    uint64_t total = (uint64_t(1) << dim) - 1;
    for (uint64_t step = 1; step <= total; ++step) {
        int bit = __builtin_ctzll(step);              // Gray code: flip row `bit`
        const uint64_t* kr = K.row_ptr(bit);
        for (int w = 0; w < K.wpr_; ++w) cur[w] ^= kr[w];
        int w = weighted_row_weight(cur.data(), K.wpr_, wts, pauli_c, scratch.data());
        if (w <= 0 || w >= best) continue;
        if (row_anticommutes_any(cur.data(), Lf, wpr)) {
            best = w;
            *wit_out = cur;
        }
    }
    return best;
}

struct FoldResult { int weight; std::vector<uint64_t> witness; int cols; };

FoldResult fold_rand_witness_cpp(const GF2Matrix& F, const GF2Matrix& Lf,
                                 const std::vector<int>& wts, int pauli_c,
                                 int trials, uint64_t seed, int pair_depth,
                                 int exhaustive_dim, int n_threads,
                                 int stop_below = 0) {
    if (n_threads < 1) n_threads = 1;
    FoldResult res;
    res.cols = F.cols_;
    GF2Matrix K = kernel_basis(F);
    if (K.rows_ > 0 && K.rows_ <= exhaustive_dim) {
        res.weight = fold_exhaustive(K, Lf, wts, pauli_c, &res.witness);
        return res;
    }
    int per = (trials + n_threads - 1) / n_threads;
    std::vector<int> results(n_threads, 1 << 30);
    std::vector<std::vector<uint64_t>> wits(n_threads);
    std::atomic<bool> stop_flag{false};
    std::vector<std::thread> pool;
    for (int t = 0; t < n_threads; ++t) {
        uint64_t s = seed + 0x9e3779b97f4a7c15ULL * (uint64_t)(t + 1);
        pool.emplace_back([&, t, s]() {
            results[t] = fold_rand_core(K, Lf, wts, pauli_c, per, s, pair_depth, &wits[t],
                                        stop_below, stop_below > 0 ? &stop_flag : nullptr);
        });
    }
    for (auto& th : pool) th.join();
    res.weight = 1 << 30;
    for (int t = 0; t < n_threads; ++t)
        if (results[t] < res.weight) { res.weight = results[t]; res.witness = wits[t]; }
    return res;
}


int compute_k_cpp(const GF2Matrix& HX, const GF2Matrix& HZ) {
    int n = (HX.rows_ > 0) ? HX.cols_ :
            (HZ.rows_ > 0) ? HZ.cols_ : 0;
    int rx = (HX.rows_ > 0) ? gf2_rank(HX) : 0;
    int rz = (HZ.rows_ > 0) ? gf2_rank(HZ) : 0;
    return n - rx - rz;
}


// =====================================================================
//  pybind11 bindings  (numpy ↔ GF2Matrix conversion at the boundary)
// =====================================================================

static py::tuple py_gf2_rref(py::array_t<int8_t> M_np) {
    auto M = GF2Matrix::from_numpy(M_np);
    auto [R, pivots] = gf2_rref(M);
    return py::make_tuple(R.to_numpy(), py::cast(pivots));
}

static int py_gf2_rank(py::array_t<int8_t> M_np) {
    if (M_np.size() == 0) return 0;
    return gf2_rank(GF2Matrix::from_numpy(M_np));
}

static py::array_t<int8_t> py_kernel_basis(py::array_t<int8_t> H_np) {
    auto H = GF2Matrix::from_numpy(H_np);
    return kernel_basis(H).to_numpy();
}

static int py_distance_rand(py::array_t<int8_t> HX_np, py::array_t<int8_t> HZ_np,
                            int trials, uint64_t seed, int pair_depth) {
    if (HX_np.size() == 0 || HZ_np.size() == 0) {
        // degenerate: n with no constraints → distance is trivially 1 (or meaningless)
        return (HX_np.ndim() == 2) ? (int)HX_np.shape(1) + 1 : 1;
    }
    auto HX = GF2Matrix::from_numpy(HX_np);
    auto HZ = GF2Matrix::from_numpy(HZ_np);
    return distance_rand_cpp(HX, HZ, trials, seed, pair_depth);
}

static int py_distance_rand_parallel(py::array_t<int8_t> HX_np, py::array_t<int8_t> HZ_np,
                                     int trials, uint64_t seed, int pair_depth,
                                     int threads) {
    if (HX_np.size() == 0 || HZ_np.size() == 0) {
        return (HX_np.ndim() == 2) ? (int)HX_np.shape(1) + 1 : 1;
    }
    auto HX = GF2Matrix::from_numpy(HX_np);
    auto HZ = GF2Matrix::from_numpy(HZ_np);
    int result;
    {   // workers touch no Python objects -> drop the GIL so they run in parallel
        py::gil_scoped_release release;
        result = distance_rand_parallel_cpp(HX, HZ, trials, seed, pair_depth, threads);
    }
    return result;
}

static py::tuple py_distance_rand_witness(py::array_t<int8_t> HX_np,
                                          py::array_t<int8_t> HZ_np,
                                          int trials, uint64_t seed,
                                          int pair_depth, int threads,
                                          int stop_below) {
    if (HX_np.size() == 0 || HZ_np.size() == 0) {
        int n = (HX_np.ndim() == 2) ? (int)HX_np.shape(1) : 0;
        return py::make_tuple(n + 1, py::str(""), py::list());
    }
    auto HX = GF2Matrix::from_numpy(HX_np);
    auto HZ = GF2Matrix::from_numpy(HZ_np);
    WitnessResult res;
    {   // workers touch no Python objects -> drop the GIL so they run in parallel
        py::gil_scoped_release release;
        res = distance_rand_witness_cpp(HX, HZ, trials, seed, pair_depth, threads, stop_below);
    }
    py::list support;
    if (res.side >= 0)
        for (int c = 0; c < res.n; ++c)
            if ((res.witness[c / 64] >> (c % 64)) & 1)
                support.append(c);
    const char* side = (res.side == 0) ? "X" : (res.side == 1) ? "Z" : "";
    return py::make_tuple(res.weight, py::str(side), support);
}

static py::tuple py_dem_rand_witness(py::array_t<int8_t> H_np,
                                     py::array_t<int8_t> L_np,
                                     int trials, uint64_t seed,
                                     int pair_depth, int threads) {
    if (H_np.size() == 0 || L_np.size() == 0)
        return py::make_tuple(py::none(), py::none());
    auto H = GF2Matrix::from_numpy(H_np);
    auto L = GF2Matrix::from_numpy(L_np);
    if (H.cols_ != L.cols_)
        throw std::runtime_error("dem_rand_witness: H and L must have the "
                                 "same number of columns (mechanisms)");
    WitnessResult res;
    {   // workers touch no Python objects -> drop the GIL so they run in parallel
        py::gil_scoped_release release;
        res = dem_rand_witness_cpp(H, L, trials, seed, pair_depth, threads);
    }
    if (res.side < 0)
        return py::make_tuple(py::none(), py::none());
    py::list support;
    for (int c = 0; c < res.n; ++c)
        if ((res.witness[c / 64] >> (c % 64)) & 1)
            support.append(c);
    return py::make_tuple(res.weight, support);
}


static py::tuple py_circulant_gb_witness(py::array_t<int8_t> HX_np,
                                         py::array_t<int8_t> HZ_np,
                                         int trials, uint64_t seed,
                                         int pair_depth, int threads) {
    if (HX_np.size() == 0 || HZ_np.size() == 0) {
        int n = (HX_np.ndim() == 2) ? (int)HX_np.shape(1) : 0;
        return py::make_tuple(n + 1, py::str(""), py::list(), 0);
    }
    auto HX = GF2Matrix::from_numpy(HX_np);
    auto HZ = GF2Matrix::from_numpy(HZ_np);
    CirculantResult res;
    {   // workers touch no Python objects -> drop the GIL so they run in parallel
        py::gil_scoped_release release;
        res = circulant_gb_witness_cpp(HX, HZ, trials, seed, pair_depth, threads);
    }
    py::list support;
    if (res.side >= 0)
        for (int c = 0; c < res.n; ++c)
            if ((res.witness[c / 64] >> (c % 64)) & 1)
                support.append(c);
    const char* side = (res.side == 0) ? "X" : (res.side == 1) ? "Z" : "";
    return py::make_tuple(res.weight, py::str(side), support, res.block_size);
}

static py::tuple py_fold_rand_witness(py::array_t<int8_t> F_np, py::array_t<int8_t> Lf_np,
                                      std::vector<int> weights, int pauli_c,
                                      int trials, uint64_t seed, int pair_depth,
                                      int exhaustive_dim, int threads,
                                      int stop_below) {
    if (F_np.ndim() != 2 || Lf_np.ndim() != 2)
        throw std::runtime_error("fold_rand_witness: expected 2D arrays");
    int cols = (int)F_np.shape(1);
    if ((int)Lf_np.shape(1) != cols)
        throw std::runtime_error("fold_rand_witness: F and Lf column counts differ");
    int ncoord = pauli_c > 0 ? pauli_c : cols;
    if ((int)weights.size() != ncoord)
        throw std::runtime_error("fold_rand_witness: weights must have one entry per orbit");
    if (pauli_c > 0 && cols != 2 * pauli_c)
        throw std::runtime_error("fold_rand_witness: a Pauli fold has 2*pauli_c columns");
    auto F = GF2Matrix::from_numpy(F_np);
    auto Lf = GF2Matrix::from_numpy(Lf_np);
    FoldResult res;
    {
        py::gil_scoped_release release;
        res = fold_rand_witness_cpp(F, Lf, weights, pauli_c, trials, seed, pair_depth,
                                    exhaustive_dim, threads, stop_below);
    }
    py::list support;
    if (!res.witness.empty())
        for (int c = 0; c < res.cols; ++c)
            if ((res.witness[c / 64] >> (c % 64)) & 1)
                support.append(c);
    if (res.witness.empty()) return py::make_tuple(py::none(), support);
    return py::make_tuple(res.weight, support);
}

static int py_compute_k(py::array_t<int8_t> HX_np, py::array_t<int8_t> HZ_np) {
    GF2Matrix HX = (HX_np.size() > 0) ? GF2Matrix::from_numpy(HX_np)
                                       : GF2Matrix(0, (HZ_np.ndim() == 2) ? (int)HZ_np.shape(1) : 0);
    GF2Matrix HZ = (HZ_np.size() > 0) ? GF2Matrix::from_numpy(HZ_np)
                                       : GF2Matrix(0, (HX_np.ndim() == 2) ? (int)HX_np.shape(1) : 0);
    return compute_k_cpp(HX, HZ);
}


// =====================================================================
//  Module definition
// =====================================================================

PYBIND11_MODULE(gf2_fast, m) {
    m.doc() = "Bit-packed GF(2) linear algebra for quantum code search (C++ accelerated)";

    m.def("gf2_rref", &py_gf2_rref,
          "RREF over GF(2). Returns (RREF_matrix, pivot_columns).",
          py::arg("M"));

    m.def("gf2_rank", &py_gf2_rank,
          "Rank of a matrix over GF(2).",
          py::arg("M"));

    m.def("kernel_basis", &py_kernel_basis,
          "GF(2) kernel basis (right nullspace). Returns rows = basis vectors.",
          py::arg("H"));

    m.def("distance_rand", &py_distance_rand,
          "Randomized upper bound on code distance min(d_X, d_Z).",
          py::arg("HX"), py::arg("HZ"),
          py::arg("trials") = 300, py::arg("seed") = 0,
          py::arg("pair_depth") = 8);

    m.def("distance_rand_parallel", &py_distance_rand_parallel,
          "Threaded randomized upper bound on min(d_X, d_Z): trials split across "
          "`threads` std::threads per side (GIL released).",
          py::arg("HX"), py::arg("HZ"),
          py::arg("trials") = 300, py::arg("seed") = 0,
          py::arg("pair_depth") = 8, py::arg("threads") = 8);

    m.def("distance_rand_witness", &py_distance_rand_witness,
          "Like distance_rand_parallel, but returns (weight, side, support): the "
          "best logical's Pauli side ('X'/'Z') and sorted qubit indices, so the "
          "trusted Python stack can validate the find. side='' if none found. "
          "When stop_below > 0, threads exit early once any logical of weight "
          "< stop_below is found.",
          py::arg("HX"), py::arg("HZ"),
          py::arg("trials") = 300, py::arg("seed") = 0,
          py::arg("pair_depth") = 8, py::arg("threads") = 8,
          py::arg("stop_below") = 0);

    m.def("dem_rand_witness", &py_dem_rand_witness,
          py::arg("H"), py::arg("L"), py::arg("trials"),
          py::arg("seed") = 0, py::arg("pair_depth") = 24,
          py::arg("threads") = 4,
          "Circuit-tier RIS (RFC 0001): min |e| with H e = 0, L e != 0 over "
          "a DEM's parity-check and observable matrices. Returns (weight, "
          "sorted mechanism indices) or (None, None). Proposes only -- "
          "callers validate with circuit_tools.witness_errors.");

    m.def("circulant_gb_witness", &py_circulant_gb_witness,
          "Structure-aware refutation for circulant generalized-bicycle codes "
          "(issue #942). DETECTS [circ(a) | circ(b)] from H itself -- never from "
          "the self-declared family tag -- and, when found, searches only the "
          "logicals supported on a single block, which is a far smaller space "
          "than the full kernel. Returns (weight, side, support, block_size); "
          "block_size is 0 when the code is not a circulant GB and nothing was "
          "searched, and side is '' when the search found nothing.",
          py::arg("HX"), py::arg("HZ"),
          py::arg("trials") = 300, py::arg("seed") = 0,
          py::arg("pair_depth") = 8, py::arg("threads") = 8);

    m.def("fold_rand_witness", &py_fold_rand_witness,
          "Orbit-fold RIS (heuristic_distance.orbit_fold_*): lightest x with F x = 0 "
          "and Lf x != 0, weight = sum of weights over supp(x) (for pauli_c > 0 the "
          "columns are (x | z) over pauli_c orbits and a pair counts once); exhaustive "
          "when the folded kernel has at most exhaustive_dim rows. Returns (weight, "
          "folded support) or (None, []) -- the caller lifts and re-validates. "
          "When stop_below > 0, threads exit early once any logical of weight "
          "< stop_below is found.",
          py::arg("F"), py::arg("Lf"), py::arg("weights"), py::arg("pauli_c") = 0,
          py::arg("trials") = 300, py::arg("seed") = 0, py::arg("pair_depth") = 8,
          py::arg("exhaustive_dim") = 14, py::arg("threads") = 4,
          py::arg("stop_below") = 0);

    m.def("compute_k", &py_compute_k,
          "Number of logical qubits: n - rank(HX) - rank(HZ).",
          py::arg("HX"), py::arg("HZ"));
}
