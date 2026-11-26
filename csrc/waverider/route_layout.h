/* v0.640, ROUTE AUDIO TO's picture (the owner's mockup, 2026-11-25): the sixteen tracks as TRACK
 * LAYERING's boxes, two rows of eight, and the routes drawn as a flowchart's lines.
 *
 * The routes are drawn as buses. A bus is a horizontal line in a lane with a vertical stub to each
 * box it joins; its sources' stubs end in a foot on their boxes (the start), its targets' stubs in a
 * dotted tip (a gap, a pixel, a gap: the end). Every source on a bus feeds every target on it, so a
 * bus is a set of routes that reads one way only: a track feeding several (the owner's 4 -> 5 and 6,
 * one foot and two tips) or several feeding one (1, 2 and 3 -> an FX track: three feet, one tip).
 * rl_bundle picks the buses (the fewest, the owner's fan-outs first); rl_solve places them.
 *
 * Three channels hold the lanes: above the top row (TOP, for buses wholly in it), between the rows
 * (MID: the top row's boxes join it from their bottom edges, the bottom row's from their tops) and
 * below the bottom row (BOT, wholly in it). Each box edge has five ports, two pixels apart; a foot
 * (three pixels wide) keeps the ports either side of it empty.
 *
 * rl_solve picks each bus's channel and lane and each stub's port so that no two buses' pixels touch:
 * buses on a lane never overlap, stubs never share a column, markers never meet. A stub that must
 * pass another bus (a crossing) is the last resort, searched away; one that remains is drawn as a
 * bridge, the bus cut a pixel either side of the stub (the held track's lines are never cut: the
 * other's stub is). When no plan fits (a box edge or a lane too full) rl_solve says so, and the
 * screen refuses the route (FULL).
 *
 * Pure C, no library calls: the ColdFire build includes it in route.c; the tests
 * (test/test_route_layout.py) compile it natively and check random route sets. The includer
 * defines RL_PUT(ctx, x, y) (canvas y up, 0..127 x 0..63). */
#ifndef ROUTE_LAYOUT_H
#define ROUTE_LAYOUT_H

#ifndef RL_STATIC
#define RL_STATIC static                /* the ColdFire build: in .data (nothing zeroes a .bss there) */
#endif

#define RL_N 16
#define RL_MAX_OUT 5
#define RL_LANES 4
#define RL_SLOTS 5
#define RL_TERMS RL_N
#define RL_NETS 40

enum { RL_TOP = 0, RL_MID = 1, RL_BOT = 2 };

/* the geometry: box c (0..7) spans x RL_BOX_X(c) .. + 12; the top row (tracks 1..8) y 35..43, the
 * bottom row (9..16) y 11..19; lanes: TOP y 48..54, MID y 24..30, BOT y 6..0 (lane 0 the nearest
 * its boxes; MID's lane 0 the nearest the bottom row). v0.642: the boxes 9 rows tall (13 until then),
 * so the screen's title bar (y 57..63, stock's own: route.c) is clear of every lane; each lane is as
 * far from its boxes as before (a target's tip: gap, pixel, gap, then its stub) */
#define RL_BOX_X(c) (5 + 15 * (c))
#define RL_ROW0_Y 35
#define RL_ROW1_Y 11
#define RL_BOX_H 8
#define RL_TITLE_Y 57                     /* v0.642: the title bar's lowest row: nothing of ours at or above it */

#define RL_BIG 100000
#define RL_CROSS 200
#define RL_COLLINEAR 60

typedef unsigned short rl_u16;

typedef struct {
    rl_u16 mask[RL_N];                  /* in: the tracks each track feeds */
    /* the buses */
    int nets;
    rl_u16 feet[RL_NETS], tips[RL_NETS];
    signed char nterm[RL_NETS];
    signed char term[RL_NETS][RL_TERMS];   /* its boxes: its sources, then its targets */
    signed char nfeet[RL_NETS];
    /* the plan */
    signed char ch[RL_NETS], lane[RL_NETS];
    signed char slot[RL_NETS][RL_TERMS];   /* each stub's port, 0..4; -1 none */
    signed char edge[RL_N * 2][RL_SLOTS];  /* box b's outer (2b) / MID (2b + 1) edge: the bus at each port */
    int cost, crossings, fits;
} rl_t;

static int rl_row(int b) { return b >= 8; }

static int rl_edge_of(int b, int ch) { return 2 * b + (ch == RL_MID); }

static int rl_x(int b, int slot) { return RL_BOX_X(b & 7) + 2 + 2 * slot; }

static int rl_lane_y(int ch, int lane)
{
    return ch == RL_TOP ? RL_ROW0_Y + RL_BOX_H + 5 + 2 * lane : ch == RL_BOT ? RL_ROW1_Y - 5 - 2 * lane
                        : RL_ROW1_Y + RL_BOX_H + 5 + 2 * lane;
}

/* the row K pixels off box B's edge toward channel CH */
static int rl_off_y(int b, int ch, int k)
{
    if (ch == RL_TOP)
        return RL_ROW0_Y + RL_BOX_H + k;
    if (ch == RL_BOT)
        return RL_ROW1_Y - k;
    return rl_row(b) ? RL_ROW1_Y + RL_BOX_H + k : RL_ROW0_Y - k;
}

/* MID: a top-row box joins from above */
static int rl_upper(int b, int ch) { return ch == RL_MID && !rl_row(b); }

static int rl_bits(unsigned m)
{
    int n = 0;
    for (; m; m &= m - 1)
        n++;
    return n;
}

/* the buses: sets of sources S and targets T with every route S x T, each route on one. Greedily the
 * one covering most routes still to draw, a track's fan-out (the mockup's) before a fan-in */
static void rl_bundle(rl_t *L)
{
    rl_u16 left[RL_N];                  /* the routes still to draw, by source */
    for (int t = 0; t < RL_N; t++)
        left[t] = (rl_u16)(L->mask[t] & ~(1u << t));
    L->nets = 0;
    for (;;) {
        int best = 0;
        rl_u16 bs = 0, bt = 0;
        for (int s = 0; s < RL_N; s++) {        /* fan-outs: T = s's targets, S = the sources of all T */
            rl_u16 T = left[s], S = 0;
            if (!T)
                continue;
            for (int u = 0; u < RL_N; u++)
                if ((left[u] & T) == T)
                    S |= (rl_u16)(1u << u);
            int v = rl_bits(S) * rl_bits(T) * 2 + 1;
            if (v > best) { best = v; bs = S; bt = T; }
        }
        for (int t = 0; t < RL_N; t++) {        /* fan-ins: S = t's sources, T = the targets all S feed */
            rl_u16 S = 0, T = 0xFFFF;
            for (int u = 0; u < RL_N; u++)
                if (left[u] >> t & 1) {
                    S |= (rl_u16)(1u << u);
                    T &= left[u];
                }
            if (rl_bits(S) < 2)
                continue;
            int v = rl_bits(S) * rl_bits(T) * 2;
            if (v > best) { best = v; bs = S; bt = T; }
        }
        if (!best || L->nets >= RL_NETS)
            break;
        int n = L->nets++, k = 0;
        L->feet[n] = bs;
        L->tips[n] = bt;
        for (int u = 0; u < RL_N; u++)
            if (bs >> u & 1) {
                L->term[n][k++] = (signed char)u;
                left[u] &= (rl_u16)~bt;
            }
        L->nfeet[n] = (signed char)k;
        for (int u = 0; u < RL_N; u++)
            if (bt >> u & 1)
                L->term[n][k++] = (signed char)u;
        L->nterm[n] = (signed char)k;
    }
}

static int rl_net_span(const rl_t *L, int n, int *lo, int *hi)
{
    int a = 1000, z = -1000;
    for (int k = 0; k < L->nterm[n]; k++) {
        if (L->slot[n][k] < 0)
            return 0;
        int x = rl_x(L->term[n][k], L->slot[n][k]);
        if (x < a) a = x;
        if (x > z) z = x;
    }
    *lo = a;
    *hi = z;
    return 1;
}

static int rl_is_foot(const rl_t *L, int n, int k) { return k < L->nfeet[n]; }

/* the cost, in parts: a bus's own (its lane, a one-row bus between the rows, a stub with no port), a
 * pair of buses' (their crossings, their buses on one lane overlapping, their stubs on one column),
 * a box edge's (a foot with a neighbour, the look of a lone stub) */
static int rl_self(const rl_t *L, int n, int *lo, int *hi)
{
    int c = 2 * L->lane[n], r0 = 0, r1 = 0;
    if (!rl_net_span(L, n, lo, hi))
        c += RL_BIG;
    for (int k = 0; k < L->nterm[n]; k++)
        if (rl_row(L->term[n][k])) r1++; else r0++;
    if (L->ch[n] == RL_MID && (!r0 || !r1))
        c += 6;                                 /* a one-row bus is drawn outside its row by choice */
    return c;
}

/* bus A's stubs against bus B (one way) */
static int rl_half(const rl_t *L, int a, int b, int lob, int hib, int *crossings)
{
    int c = 0;
    for (int k = 0; k < L->nterm[a]; k++) {
        int t = L->term[a][k], x = rl_x(t, L->slot[a][k]);
        if (x > lob && x < hib) {
            int up = rl_upper(t, L->ch[a]);
            if (up ? L->lane[b] > L->lane[a] : L->lane[b] < L->lane[a]) {
                c += RL_CROSS;                  /* a's stub passes b's bus */
                ++*crossings;
            }
        }
        if (L->ch[a] == RL_MID && rl_upper(t, RL_MID))
            for (int j = 0; j < L->nterm[b]; j++) {   /* one column, from above and below */
                int u = L->term[b][j];
                if (rl_upper(u, RL_MID) || rl_x(u, L->slot[b][j]) != x)
                    continue;
                c += L->lane[a] <= L->lane[b] ? RL_BIG : RL_COLLINEAR;
            }
    }
    return c;
}

static int rl_pair(const rl_t *L, int a, int b, int *crossings)
{
    int loa, hia, lob, hib;
    if (L->ch[a] != L->ch[b] || !rl_net_span(L, a, &loa, &hia) || !rl_net_span(L, b, &lob, &hib))
        return 0;
    int c = 0;
    if (L->lane[a] == L->lane[b] && !(hia + 3 <= lob || hib + 3 <= loa))
        c += RL_BIG;                            /* buses on one lane overlap */
    return c + rl_half(L, a, b, lob, hib, crossings) + rl_half(L, b, a, loa, hia, crossings);
}

static int rl_edge_cost(const rl_t *L, int e)
{
    int c = 0, used = 0;
    for (int s = 0; s < RL_SLOTS; s++) {
        int n = L->edge[e][s];
        if (n < 0)
            continue;
        used++;
        if (L->feet[n] >> (e / 2) & 1 && rl_edge_of(e / 2, L->ch[n]) == e)   /* a foot keeps its */
            if ((s > 0 && L->edge[e][s - 1] >= 0) || (s < RL_SLOTS - 1 && L->edge[e][s + 1] >= 0))
                c += RL_BIG;                                                  /* neighbours empty */
    }
    if (used == 1 && L->edge[e][2] < 0)
        c += 1;                                 /* the look: a single stub centred */
    return c;
}

static int rl_cost(rl_t *L)
{
    int cost = 0, crossings = 0, lo, hi;
    for (int n = 0; n < L->nets; n++)
        cost += rl_self(L, n, &lo, &hi);
    for (int a = 0; a < L->nets; a++)
        for (int b = a + 1; b < L->nets; b++)
            cost += rl_pair(L, a, b, &crossings);
    for (int e = 0; e < RL_N * 2; e++)
        cost += rl_edge_cost(L, e);
    L->cost = cost;
    L->crossings = crossings;
    L->fits = cost < RL_BIG;
    return cost;
}

/* the part of the cost that buses N0 and N1 (-1: only N0) take part in: their own, their pairs', and
 * every edge of their boxes'. A move of theirs changes the cost by this part's change */
static int rl_part(const rl_t *L, int n0, int n1)
{
    int c = 0, x = 0, lo, hi;
    unsigned edges = 0;
    for (int i = 0; i < 2; i++) {
        int n = i ? n1 : n0;
        if (n < 0)
            continue;
        c += rl_self(L, n, &lo, &hi);
        for (int b = 0; b < L->nets; b++)
            if (b != n0 && b != n1)
                c += rl_pair(L, n, b, &x);
        for (int k = 0; k < L->nterm[n]; k++)
            edges |= 1u << L->term[n][k];
    }
    if (n1 >= 0)
        c += rl_pair(L, n0, n1, &x);
    for (int b = 0; b < RL_N; b++)
        if (edges >> b & 1)
            c += rl_edge_cost(L, 2 * b) + rl_edge_cost(L, 2 * b + 1);
    return c;
}

/* the bus's direction at its terminal K: -1 all its other boxes left, 1 right, 0 both or above/below */
static int rl_dir(const rl_t *L, int n, int k)
{
    int c = L->term[n][k] & 7, l = 0, r = 0;
    for (int j = 0; j < L->nterm[n]; j++) {
        int d = (L->term[n][j] & 7) - c;
        if (j == k) continue;
        if (d < 0) l = 1;
        if (d > 0) r = 1;
    }
    return l && !r ? -1 : r && !l ? 1 : 0;
}

static void rl_unplace(rl_t *L, int n)
{
    for (int k = 0; k < L->nterm[n]; k++) {
        int s = L->slot[n][k];
        if (s >= 0)
            L->edge[rl_edge_of(L->term[n][k], L->ch[n])][s] = -1;
        L->slot[n][k] = -1;
    }
}

static void rl_place(rl_t *L, int n)
{
    static const signed char pref[4][RL_SLOTS] = {{0, 1, 2, 3, 4}, {2, 1, 3, 0, 4}, {4, 3, 2, 1, 0},
                                                  {2, 0, 4, 1, 3}};
    for (int k = 0; k < L->nterm[n]; k++) {
        signed char *e = L->edge[rl_edge_of(L->term[n][k], L->ch[n])];
        int empty = 1;
        for (int s = 0; s < RL_SLOTS; s++)
            if (e[s] >= 0) empty = 0;
        const signed char *p = pref[empty ? 1 : rl_is_foot(L, n, k) ? 3 : rl_dir(L, n, k) + 1];
        L->slot[n][k] = -1;
        for (int i = 0; i < RL_SLOTS; i++)
            if (e[(int)p[i]] < 0) {
                L->slot[n][k] = p[i];
                e[(int)p[i]] = (signed char)n;
                break;
            }
    }
}

static int rl_term_of(const rl_t *L, int n, int b)
{
    for (int k = 0; k < L->nterm[n]; k++)
        if (L->term[n][k] == b)
            return k;
    return -1;
}

/* the stubs of bus N: each moved to the port (or swapped with the bus there) that lowers the cost.
 * -> the cost */
static int rl_ports(rl_t *L, int n, int cost)
{
    for (int k = 0; k < L->nterm[n]; k++) {
        int b = L->term[n][k], s0 = L->slot[n][k];
        if (s0 < 0)
            continue;
        signed char *e = L->edge[rl_edge_of(b, L->ch[n])];
        for (int s = 0; s < RL_SLOTS; s++) {
            if (s == s0)
                continue;
            int m = e[s], km = m >= 0 ? rl_term_of(L, m, b) : -1;
            int before = rl_part(L, n, m);
            e[s] = (signed char)n; e[s0] = (signed char)m;
            L->slot[n][k] = (signed char)s;
            if (m >= 0) L->slot[m][km] = (signed char)s0;
            int v = cost - before + rl_part(L, n, m);
            if (v < cost) {
                cost = v;
                s0 = s;
            } else {
                e[s0] = (signed char)n; e[s] = (signed char)m;
                L->slot[n][k] = (signed char)s0;
                if (m >= 0) L->slot[m][km] = (signed char)s;
            }
        }
    }
    return cost;
}

typedef struct {
    signed char ch[RL_NETS], lane[RL_NETS], slot[RL_NETS][RL_TERMS], edge[RL_N * 2][RL_SLOTS];
} rl_plan_t;

static void rl_save(const rl_t *L, rl_plan_t *P)
{
    for (int n = 0; n < L->nets; n++) {
        P->ch[n] = L->ch[n]; P->lane[n] = L->lane[n];
        for (int k = 0; k < RL_TERMS; k++) P->slot[n][k] = L->slot[n][k];
    }
    for (int e = 0; e < RL_N * 2; e++)
        for (int s = 0; s < RL_SLOTS; s++) P->edge[e][s] = L->edge[e][s];
}

static void rl_load(rl_t *L, const rl_plan_t *P)
{
    for (int n = 0; n < L->nets; n++) {
        L->ch[n] = P->ch[n]; L->lane[n] = P->lane[n];
        for (int k = 0; k < RL_TERMS; k++) L->slot[n][k] = P->slot[n][k];
    }
    for (int e = 0; e < RL_N * 2; e++)
        for (int s = 0; s < RL_SLOTS; s++) L->edge[e][s] = P->edge[e][s];
}

/* one search from a first plan: buses placed in ORDER, a one-row bus between the rows when
 * MIDFIRST; then moves (a bus's channel and lane, then its stubs' ports re-picked; a stub's port)
 * while any helps */
static int rl_search(rl_t *L, const signed char *order, int midfirst)
{
    for (int i = 0; i < RL_N * 2; i++)
        for (int s = 0; s < RL_SLOTS; s++)
            L->edge[i][s] = -1;
    for (int n = 0; n < L->nets; n++) {
        int r0 = 0, r1 = 0;
        for (int k = 0; k < L->nterm[n]; k++)
            if (rl_row(L->term[n][k])) r1++; else r0++;
        L->ch[n] = r0 && r1 ? RL_MID : midfirst ? RL_MID : r1 ? RL_BOT : RL_TOP;
        L->lane[n] = 0;
        for (int k = 0; k < L->nterm[n]; k++)
            L->slot[n][k] = -1;
    }
    int cost = rl_cost(L);
    for (int i = 0; i < L->nets; i++) {
        int n = order[i], best = -1, bc = 0, before = rl_part(L, n, -1);
        for (int l = 0; l < RL_LANES; l++) {
            L->lane[n] = (signed char)l;
            rl_place(L, n);
            int c = cost - before + rl_part(L, n, -1);
            if (best < 0 || c < bc) { best = l; bc = c; }
            rl_unplace(L, n);
        }
        L->lane[n] = (signed char)best;
        rl_place(L, n);
        cost = rl_ports(L, n, bc);
    }
    for (int pass = 0; pass < 12 && cost; pass++) {
        int better = 0;
        for (int i = 0; i < L->nets; i++) {
            int n = order[i], r0 = 0, r1 = 0;
            for (int k = 0; k < L->nterm[n]; k++)
                if (rl_row(L->term[n][k])) r1++; else r0++;
            int ch0 = L->ch[n], ln0 = L->lane[n], bc = cost, bch = -1, bln = 0;
            signed char sl0[RL_TERMS];
            for (int k = 0; k < L->nterm[n]; k++)
                sl0[k] = L->slot[n][k];
            int before = rl_part(L, n, -1);
            RL_STATIC rl_plan_t keep;
            rl_save(L, &keep);
            for (int c = 0; c < 3; c++) {
                if ((c == RL_TOP && r1) || (c == RL_BOT && r0))
                    continue;
                for (int l = 0; l < RL_LANES; l++) {
                    if (c == ch0 && l == ln0)
                        continue;
                    rl_unplace(L, n);
                    L->ch[n] = (signed char)c;
                    L->lane[n] = (signed char)l;
                    rl_place(L, n);
                    int v = cost - before + rl_part(L, n, -1);
                    if (v < bc + RL_CROSS) {                /* close: worth its ports re-picked (which */
                        v = rl_ports(L, n, v);              /* may move other buses' stubs too) */
                        if (v < bc) { bc = v; bch = c; bln = l; }
                        rl_load(L, &keep);
                        continue;
                    }
                    rl_unplace(L, n);
                    L->ch[n] = (signed char)ch0;
                    L->lane[n] = (signed char)ln0;
                    for (int k = 0; k < L->nterm[n]; k++) {   /* back as it was */
                        L->slot[n][k] = sl0[k];
                        if (sl0[k] >= 0)
                            L->edge[rl_edge_of(L->term[n][k], ch0)][(int)sl0[k]] = (signed char)n;
                    }
                }
            }
            if (bch >= 0) {
                rl_unplace(L, n);
                L->ch[n] = (signed char)bch;
                L->lane[n] = (signed char)bln;
                rl_place(L, n);
                cost = rl_ports(L, n, cost - before + rl_part(L, n, -1));
                better = 1;
            }
        }
        for (int n = 0; n < L->nets; n++) {
            int v = rl_ports(L, n, cost);
            if (v < cost) { cost = v; better = 1; }
        }
        if (!better)
            break;
    }
    return rl_cost(L);
}

/* -> 1 when a plan fits the screen */
static int rl_solve(rl_t *L)
{
    rl_bundle(L);
    /* first plans: narrow buses first (nearest their boxes), wide first, as bundled, reversed; and
     * narrow first with one-row buses between the rows */
    RL_STATIC signed char order[4][RL_NETS];
    int span[RL_NETS];
    for (int n = 0; n < L->nets; n++) {
        int a = 99, z = -1;
        for (int k = 0; k < L->nterm[n]; k++) {
            int c = L->term[n][k] & 7;
            if (c < a) a = c;
            if (c > z) z = c;
        }
        span[n] = z - a;
        order[0][n] = order[1][n] = order[2][n] = (signed char)n;
        order[3][n] = (signed char)(L->nets - 1 - n);
    }
    for (int i = 1; i < L->nets; i++)
        for (int j = i; j > 0; j--) {
            signed char *o = order[0], *w = order[1];
            if (span[(int)o[j]] < span[(int)o[j - 1]]) { signed char x = o[j]; o[j] = o[j - 1]; o[j - 1] = x; }
            if (span[(int)w[j]] > span[(int)w[j - 1]]) { signed char x = w[j]; w[j] = w[j - 1]; w[j - 1] = x; }
        }
    static const signed char tries[5][2] = {{0, 0}, {1, 0}, {2, 0}, {3, 0}, {0, 1}};
    RL_STATIC rl_plan_t best;
    int bc = -1;
    for (int r = 0; r < 5 && (bc < 0 || bc >= RL_CROSS) && !(r >= 2 && bc >= RL_BIG); r++) {
        int c = rl_search(L, order[(int)tries[r][0]], tries[r][1]);
        if (bc < 0 || c < bc) {
            bc = c;
            rl_save(L, &best);
        }
    }
    rl_load(L, &best);
    rl_cost(L);
    return L->fits;
}

/* drawing. HI the held track (-1 none): its routes solid (its stub, the bus from it to each target, the
 * targets' stubs); everything else dotted, the markers always solid */
static int rl_hi_span(const rl_t *L, int n, int hi, int *a, int *z)
{
    int k = rl_term_of(L, n, hi);
    if (hi < 0 || k < 0 || !rl_is_foot(L, n, k) || L->slot[n][k] < 0)
        return 0;
    int x = rl_x(hi, L->slot[n][k]), lo = x, hx = x;
    for (int j = L->nfeet[n]; j < L->nterm[n]; j++) {
        int u = rl_x(L->term[n][j], L->slot[n][j]);
        if (u < lo) lo = u;
        if (u > hx) hx = u;
    }
    *a = lo;
    *z = hx;
    return 1;
}

static int rl_solid_bus(const rl_t *L, int n, int hi, int x)
{
    int a, z;
    return rl_hi_span(L, n, hi, &a, &z) && x >= a && x <= z;
}

static int rl_solid_stub(const rl_t *L, int n, int hi, int k)
{
    int a, z;
    return rl_hi_span(L, n, hi, &a, &z) && (k >= L->nfeet[n] || L->term[n][k] == hi);
}

/* a stub of another bus crosses bus B's lane at X: -> its bus, its terminal in *KK; -1 none */
static int rl_stub_at(const rl_t *L, int b, int x, int *kk)
{
    int lo, hi;
    if (!rl_net_span(L, b, &lo, &hi) || x <= lo || x >= hi)
        return -1;
    int ly = rl_lane_y(L->ch[b], L->lane[b]);
    for (int a = 0; a < L->nets; a++) {
        if (a == b || L->ch[a] != L->ch[b])
            continue;
        for (int k = 0; k < L->nterm[a]; k++) {
            int t = L->term[a][k];
            if (L->slot[a][k] < 0 || rl_x(t, L->slot[a][k]) != x)
                continue;
            int y = rl_lane_y(L->ch[a], L->lane[a]), ey = rl_off_y(t, L->ch[a], 1);
            if (ly > (y < ey ? y : ey) && ly < (y < ey ? ey : y)) {
                *kk = k;
                return a;
            }
        }
    }
    return -1;
}

#ifndef RL_DOT
#define RL_DOT(x, y) (((x) + (y)) & 1)
#endif

static void rl_draw_net(const rl_t *L, int n, int hi, void *ctx)
{
    int lo, hix;
    if (!rl_net_span(L, n, &lo, &hix))
        return;
    int ch = L->ch[n], ly = rl_lane_y(ch, L->lane[n]);
    for (int x = lo; x <= hix; x++) {            /* the bus, bridged where a stub goes over it */
        int cut = 0, sb = rl_solid_bus(L, n, hi, x);
        for (int d = -1; d <= 1 && !cut; d++) {
            int k, a = rl_stub_at(L, n, x + d, &k);
            if (a >= 0 && !(rl_solid_bus(L, n, hi, x + d) && !rl_solid_stub(L, a, hi, k)))
                cut = 1;
        }
        if (!cut && (sb || !RL_DOT(x, ly)))
            RL_PUT(ctx, x, ly);
    }
    for (int k = 0; k < L->nterm[n]; k++) {
        int t = L->term[n][k], x = rl_x(t, L->slot[n][k]), foot = rl_is_foot(L, n, k);
        int ey = rl_off_y(t, ch, foot ? 1 : 4), step = ly > ey ? 1 : -1, ss = rl_solid_stub(L, n, hi, k);
        for (int y = ey; y != ly; y += step) {   /* the stub, cut where it goes under a held bus */
            int cut = 0;
            for (int b = 0; b < L->nets && !cut; b++) {
                int kk, by;
                if (b == n || L->ch[b] != ch)
                    continue;
                by = rl_lane_y(ch, L->lane[b]);
                if (y >= by - 1 && y <= by + 1 && rl_stub_at(L, b, x, &kk) == n && kk == k
                    && rl_solid_bus(L, b, hi, x) && !ss)
                    cut = 1;
            }
            if (!cut && (ss || !RL_DOT(x, y)))
                RL_PUT(ctx, x, y);
        }
        if (foot) {                              /* a source's foot on its box */
            int y = rl_off_y(t, ch, 1);
            RL_PUT(ctx, x - 1, y);
            RL_PUT(ctx, x, y);
            RL_PUT(ctx, x + 1, y);
        } else {                                 /* a target's dotted tip: gap, pixel, gap, the box */
            RL_PUT(ctx, x, rl_off_y(t, ch, 2));
        }
    }
}

static void rl_draw(const rl_t *L, int hi, void *ctx)
{
    for (int n = 0; n < L->nets; n++)
        rl_draw_net(L, n, hi, ctx);
}

#endif
