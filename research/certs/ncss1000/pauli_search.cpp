// Exact bounded Pauli-distance search. Input site labels X=1, Z=2, Y=3.
// An action is 3*q + label-1. Prefixes are suboperators on distinct sites.
#include <array>
#include <bit>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <omp.h>
#include <stdexcept>
#include <string>
#include <vector>

using namespace std;
using U64 = uint64_t;
constexpr int N = 1000, M = 875, AW = 3 * N, SW = (M + 63) / 64, VW = (2 * N + 63) / 64;
using Syndrome = array<U64, SW>;
using Word = array<U64, VW>;
inline void flip(Syndrome &s, int c) {
    s[c / 64] ^= U64(1) << (c % 64);
}
inline void bitflip(Word &s, int c) {
    s[c / 64] ^= U64(1) << (c % 64);
}
struct Small {
    int n = 0;
    array<int, 16> v{};
    void add(int a) {
        if (n == int(v.size()))
            throw runtime_error("adjacency exceeds capacity");
        v[n++] = a;
    }
};
int n, m, budget;
Small check_actions[M], action_checks[AW], site_checks[N], row_terms[M];
Syndrome conflicts[M];
Word pivots[2 * N];
int row_label[M][N], tie_site[M], tie_bit[M];
uint64_t row_signature[M], action_signature[AW];
vector<uint64_t> pair_filter;
constexpr unsigned FILTER_BITS = 28;
uint64_t mix(uint64_t v) {
    v += 0x9e3779b97f4a7c15ULL;
    v = (v ^ (v >> 30)) * 0xbf58476d1ce4e5b9ULL;
    v = (v ^ (v >> 27)) * 0x94d049bb133111ebULL;
    return v ^ (v >> 31);
}
inline unsigned slot(uint64_t h) {
    return h & ((1u << FILTER_BITS) - 1);
}
void mark(uint64_t h) {
    auto t = slot(h);
    pair_filter[t >> 6] |= U64(1) << (t & 63);
}
bool could_be_pair(uint64_t h) {
    auto t = slot(h);
    return (pair_filter[t >> 6] >> (t & 63)) & 1;
}
int leading(const Word &w) {
    for (int i = VW - 1; i >= 0; i--)
        if (w[i])
            return 64 * i + 63 - countl_zero(w[i]);
    return -1;
}
void xor_word(Word &w, const Word &v) {
    for (int i = 0; i < VW; i++)
        w[i] ^= v[i];
}
void put_label(Word &w, int a) {
    int q = a / 3, t = a % 3 + 1;
    if (t & 1)
        bitflip(w, 2 * q);
    if (t & 2)
        bitflip(w, 2 * q + 1);
}
void init(istream &in) {
    if (!(in >> n >> m) || n < 1 || n > N || m < 1 || m > M)
        throw runtime_error("input dimensions");
    for (int c = 0; c < m; c++) {
        row_signature[c] = mix(c + 1);
        int w;
        if (!(in >> w) || w < 1 || w > 8)
            throw runtime_error("row size");
        Word gen{};
        for (int i = 0; i < w; i++) {
            int a;
            if (!(in >> a) || a < 0 || a >= 3 * n)
                throw runtime_error("row action");
            int q = a / 3, t = a % 3 + 1;
            if (row_label[c][q])
                throw runtime_error("duplicate site");
            row_terms[c].add(a);
            row_label[c][q] = t;
            site_checks[q].add(c);
            put_label(gen, a);
            for (int p = 1; p <= 3; p++)
                if (p != t) {
                    int b = 3 * q + p - 1;
                    action_checks[b].add(c);
                    check_actions[c].add(b);
                    action_signature[b] ^= row_signature[c];
                }
        }
        int high = leading(gen);
        tie_site[c] = high / 2;
        tie_bit[c] = 1 << (high % 2);
        for (int k = high; k >= 0; k = leading(gen)) {
            if (!pivots[k][k / 64]) {
                pivots[k] = gen;
                break;
            }
            xor_word(gen, pivots[k]);
        }
    }
    string extra;
    if (in >> extra)
        throw runtime_error("trailing input");
    for (int c = 0; c < m; c++) {
        auto &terms = row_terms[c];
        for (int j = 0; j < terms.n; j++) {
            auto &adj = site_checks[terms.v[j] / 3];
            for (int k = 0; k < adj.n; k++)
                conflicts[c][adj.v[k] / 64] |= U64(1) << (adj.v[k] % 64);
        }
    }
    // The image of all suffixes of length 0, 1, or 2 under a linear syndrome
    // map. Collisions only retain extra branches. A leaf always uses the
    // full syndrome and the actual stabilizer rows.
    pair_filter.assign((1u << FILTER_BITS) / 64, 0);
    mark(0);
    for (int a = 0; a < 3 * n; a++) {
        mark(action_signature[a]);
        for (int b = 0; b < a; b++)
            if (a / 3 != b / 3)
                mark(action_signature[a] ^ action_signature[b]);
    }
}
struct Search {
    Syndrome syndrome{};
    uint64_t signature = 0, nodes = 0, zeros = 0;
    array<unsigned char, AW> blocked{};
    array<unsigned char, N> labels{};
    array<unsigned char, M> score{};
    array<int, 32> path{};
    vector<int> found;
    int start = 0;
    void toggle(int a) {
        const auto &adj = action_checks[a];
        for (int j = 0; j < adj.n; j++)
            flip(syndrome, adj.v[j]);
        signature ^= action_signature[a];
    }
    // For each generator, lifting this prefix to a full word can only
    // increase 2 * identical_labels + different_nonidentity_labels. At
    // equality we can keep the smaller of the two interleaved bit strings.
    bool insert(int a) {
        int q = a / 3, t = a % 3 + 1;
        labels[q] = t;
        const auto &adj = site_checks[q];
        bool good = true;
        for (int j = 0; j < adj.n; j++) {
            int c = adj.v[j];
            score[c] += 1 + (t == row_label[c][q]);
            if (score[c] > row_terms[c].n ||
                (score[c] == row_terms[c].n && (labels[tie_site[c]] & tie_bit[c])))
                good = false;
        }
        toggle(a);
        return good;
    }
    void remove(int a) {
        int q = a / 3, t = a % 3 + 1;
        const auto &adj = site_checks[q];
        for (int j = 0; j < adj.n; j++) {
            int c = adj.v[j];
            score[c] -= 1 + (t == row_label[c][q]);
        }
        labels[q] = 0;
        toggle(a);
    }
    bool allowed(int a) const {
        return a / 3 >= start && !labels[a / 3] && !blocked[a];
    }
    bool logical(int depth) {
        ++zeros;
        Word w{};
        for (int j = 0; j < depth; j++)
            put_label(w, path[j]);
        for (int k = leading(w); k >= 0; k = leading(w)) {
            if (!pivots[k][k / 64]) {
                found.assign(path.begin(), path.begin() + depth);
                return true;
            }
            xor_word(w, pivots[k]);
        }
        return false;
    }
    // A future action has contributions only on one site. Checks with disjoint
    // sets of incident sites therefore consume distinct units of the budget.
    bool search(int depth) {
        ++nodes;
        int rem = budget - depth;
        if (rem <= 2 && !could_be_pair(signature))
            return false;
        Syndrome pending = syndrome;
        int count = 0, chosen = -1, best = 17;
        for (int i = 0; i < SW; i++)
            while (pending[i]) {
                int r = 64 * i + countr_zero(pending[i]);
                if (++count > rem)
                    return false;
                const Small &acts = check_actions[r];
                int avail = 0;
                for (int j = 0; j < acts.n; j++)
                    avail += allowed(acts.v[j]);
                if (!avail)
                    return false;
                if (avail < best) {
                    best = avail;
                    chosen = r;
                }
                for (int k = i; k < SW; k++)
                    pending[k] &= ~conflicts[r][k];
            }
        if (chosen < 0)
            return logical(depth);
        const Small &acts = check_actions[chosen];
        // Exclude only this action in subsequent siblings. Another label
        // on this qubit can commute with the chosen check and occur later.
        Small tried;
        for (int j = 0; j < acts.n; j++) {
            int a = acts.v[j];
            if (!allowed(a))
                continue;
            // Necessary condition for a suffix on at most two sites.
            if (rem <= 3 && !could_be_pair(signature ^ action_signature[a]))
                continue;
            path[depth] = a;
            bool okay = insert(a);
            bool hit = okay && search(depth + 1);
            remove(a);
            if (hit)
                return true;
            blocked[a] = 1;
            tried.add(a);
        }
        for (int j = 0; j < tried.n; j++)
            blocked[tried.v[j]] = 0;
        return false;
    }
};
int main(int argc, char **argv) {
    if (argc != 5) {
        cerr << "usage: pauli_search MATRIX.txt W FIRST_ACTION END_ACTION\n";
        return 2;
    }
    ifstream f(argv[1]);
    init(f);
    budget = stoi(argv[2]);
    int lo = stoi(argv[3]), hi = stoi(argv[4]);
    if (budget < 1 || budget > 30 || lo < 0 || hi > 3 * n || lo >= hi)
        throw runtime_error("search range");
#pragma omp parallel for schedule(dynamic, 1)
    for (int a = lo; a < hi; a++) {
        Search s;
        s.start = a / 3;
        s.path[0] = a;
        // The smallest occupied qubit has this specific Pauli action.
        bool hit = s.insert(a) && s.search(1);
#pragma omp critical
        {
            cout << "root " << a << " nodes " << s.nodes << " zero " << s.zeros;
            if (hit) {
                cout << " witness";
                for (int b : s.found)
                    cout << " " << b;
            }
            cout << endl;
        }
    }
}
