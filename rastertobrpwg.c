/*
 * rastertobrpwg - an open CUPS filter for Brother ink-tank printers
 * (DCP-T2xx/T4xx/T5xx/T7xx/T8xx, MFC-T9xx with driver generation 3.5 / 3.6).
 *
 * These printers take a plain-text PJL job header followed by PWG Raster
 * (PWG 5102.4). This filter was written by watching the OUTPUT of Brother's
 * own Linux filter, run as a black box, and matching it byte for byte.
 * Nothing from Brother's program was read or copied. Brother's licence allows
 * copying, changing and sharing its driver for any purpose in any case.
 *
 * The job header for each model and each setting is not coded here. It comes
 * from the PPD, as "brLineNN" and "brSet<Option> <Choice>" attributes that
 * were generated from Brother's own output (see make_ppds.py).
 *
 * Ways to run it:
 *   as a CUPS filter:  rastertobrpwg job user title copies options [file]
 *   test tools:
 *     rastertobrpwg --ppm [--ppd file] [--opts "A=b C=d"] [--set SPEC] < pages.ppm
 *     rastertobrpwg --header ppd-file "A=b C=d"      (prints the job header only)
 *     rastertobrpwg --pwg ppd-file "A=b" W H BPP     (prints the picture header only)
 *     rastertobrpwg --dump-ppm [ppd "A=b"] < cups-raster   (raster to PPM on the same sheet, for tests)
 *
 * Driver for Anything, 28 Nov 2026. MIT licence.
 */
#include <cups/cups.h>
#include <cups/ppd.h>
#include <cups/raster.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define PWG_HEADER_SIZE 1796
/* Identical rows packed under one repeat byte. Brother's ink-tank filter never
   repeats a line more than once (2); its MFC-J/DCP-J inkjet filter goes to the
   PWG limit (256). Set per model by the PPD attribute brSameLines. */
static unsigned g_same_lines = 2;
#define MAX_LINES 40
#define LINE_LEN 200
#define LOG_PREFIX "@PJL JOBSETTINGLOG DRIVER="

/* ------------------------------------------------------------ job header */
typedef struct { int n; char line[MAX_LINES][LINE_LEN]; } header_t;

static void header_add(header_t *h, const char *s) {
  if (h->n < MAX_LINES) { strncpy(h->line[h->n], s, LINE_LEN - 1); h->line[h->n][LINE_LEN - 1] = 0; h->n++; }
}

/* Built-in fallback: the DCP-T536DW default header, used when no PPD is given. */
static void header_builtin(header_t *h) {
  static const char *const def[] = {
    "@PJL SET HOLD=OFF", "@PJL SET STRINGCODESET=UTF8", "@PJL SET PAPER=LETTER", "@PJL SET BORDERLESS=OFF",
    "@PJL SET JTTOPMARGIN=300", "@PJL SET JTBOTMARGIN=300", "@PJL SET JTLEFTMARGIN=300", "@PJL SET JTRIGHTMARGIN=300",
    "@PJL SET RENDERMODE=COLOR", "@PJL SET PRINTQUALITY=NORMAL", "@PJL SET DUPLEX=OFF", "@PJL SET MEDIATYPE=REGULAR",
    "@PJL SET MANUALFEED=OFF", "@PJL SET SOURCETRAY=AUTO",
    LOG_PREFIX "I0004036110000000100020001000200000007", "@PJL SET FIDELITY=TRUE", NULL };
  int i; h->n = 0;
  for (i = 0; def[i]; i++) header_add(h, def[i]);
}

static int header_from_ppd(header_t *h, ppd_file_t *ppd) {
  int i; char name[16]; ppd_attr_t *a;
  h->n = 0;
  for (i = 1; i < MAX_LINES; i++) {
    snprintf(name, sizeof name, "brLine%02d", i);
    if (!(a = ppdFindAttr(ppd, name, NULL)) || !a->value) break;
    header_add(h, a->value);
  }
  return h->n;
}

static int find_key(const header_t *h, const char *key) {
  char pre[80]; int i; size_t n;
  snprintf(pre, sizeof pre, "@PJL SET %s=", key); n = strlen(pre);
  for (i = 0; i < h->n; i++) if (!strncmp(h->line[i], pre, n)) return i;
  return -1;
}

/* Apply one change list: "KEY=VALUE;LOG@offset=chars;MOVE=KEY>AFTERKEY". */
static void header_apply(header_t *h, const char *spec) {
  char buf[512], *tok, *save = NULL;
  strncpy(buf, spec, sizeof buf - 1); buf[sizeof buf - 1] = 0;
  for (tok = strtok_r(buf, ";", &save); tok; tok = strtok_r(NULL, ";", &save)) {
    char *eq = strchr(tok, '='); int i;
    if (!eq) continue;
    *eq++ = 0;
    if (!strncmp(tok, "LOG@", 4)) {
      size_t off = (size_t)atoi(tok + 4), pl = strlen(LOG_PREFIX);
      for (i = 0; i < h->n; i++)
        if (!strncmp(h->line[i], LOG_PREFIX, pl) && pl + off + strlen(eq) <= strlen(h->line[i]))
          memcpy(h->line[i] + pl + off, eq, strlen(eq));
    } else if (!strcmp(tok, "MOVE")) {
      char *gt = strchr(eq, '>'); int from, after; char tmp[LINE_LEN];
      if (!gt) continue;
      *gt++ = 0;
      if ((from = find_key(h, eq)) < 0) continue;
      memcpy(tmp, h->line[from], LINE_LEN);
      memmove(h->line[from], h->line[from + 1], (size_t)(h->n - from - 1) * LINE_LEN); h->n--;
      if ((after = find_key(h, gt)) < 0) after = h->n - 1;
      memmove(h->line[after + 2], h->line[after + 1], (size_t)(h->n - after - 1) * LINE_LEN);
      memcpy(h->line[after + 1], tmp, LINE_LEN); h->n++;
    } else if ((i = find_key(h, tok)) >= 0) {
      snprintf(h->line[i], LINE_LEN, "@PJL SET %s=%s", tok, eq);
    }
  }
}

static unsigned g_pts[2];  /* page size in points as Brother states it, 0 = work it out */
static unsigned g_dots[2]; /* the sheet in dots as Brother sends it, 0 = work it out */
static int g_turn;         /* 1 = Brother turns this paper size upside down */

static const char *const SET_OPTIONS[] = { "PageSize", "MediaType", "cupsPrintQuality", "ColorModel", "Duplex", "InputSlot", NULL };

static void header_apply_ppd_choices(header_t *h, ppd_file_t *ppd) {
  int i; char name[64]; ppd_choice_t *c; ppd_attr_t *a;
  for (i = 0; SET_OPTIONS[i]; i++) {
    if (!(c = ppdFindMarkedChoice(ppd, SET_OPTIONS[i]))) continue;
    snprintf(name, sizeof name, "brSet%s", SET_OPTIONS[i]);
    if ((a = ppdFindAttr(ppd, name, c->choice)) && a->value) header_apply(h, a->value);
  }
}

static void header_write(const header_t *h, FILE *out) {
  int i;
  fputs("\x1b%-12345X@PJL \n", out);
  for (i = 0; i < h->n; i++) { fputs(h->line[i], out); fputc('\n', out); }
  fputs("@PJL ENTER LANGUAGE=PWGRASTER\n", out);
}

/* Build the header for a PPD plus an option string such as "PageSize=A4 ColorModel=Gray". */
static int header_for(header_t *h, const char *ppd_path, const char *optstr) {
  ppd_file_t *ppd; cups_option_t *opts = NULL; int n;
  if (!ppd_path || !(ppd = ppdOpenFile(ppd_path))) { header_builtin(h); return ppd_path ? -1 : 0; }
  ppdMarkDefaults(ppd);
  n = cupsParseOptions(optstr ? optstr : "", 0, &opts);
  cupsMarkOptions(ppd, n, opts);
  if (!header_from_ppd(h, ppd)) header_builtin(h);
  header_apply_ppd_choices(h, ppd);
  {
    ppd_choice_t *c = ppdFindMarkedChoice(ppd, "PageSize"); ppd_attr_t *a;
    g_pts[0] = g_pts[1] = g_dots[0] = g_dots[1] = 0;
    if (c && (a = ppdFindAttr(ppd, "brPts", c->choice)) && a->value) sscanf(a->value, "%u %u", &g_pts[0], &g_pts[1]);
    if (c && (a = ppdFindAttr(ppd, "brDots", c->choice)) && a->value) sscanf(a->value, "%u %u", &g_dots[0], &g_dots[1]);
    g_turn = (c && (a = ppdFindAttr(ppd, "brTurn", c->choice)) && a->value && !strcmp(a->value, "180"));
    g_same_lines = 2;
    if ((a = ppdFindAttr(ppd, "brSameLines", NULL)) && a->value) {
      unsigned n = (unsigned)strtoul(a->value, NULL, 10);
      if (n >= 1 && n <= 256) g_same_lines = n;
    }
  }
  cupsFreeOptions(n, opts);
  ppdClose(ppd);
  return 0;
}

/* ------------------------------------------------------------ picture data */
static void put_be32(unsigned char *p, unsigned v) {
  p[0] = (unsigned char)(v >> 24); p[1] = (unsigned char)(v >> 16);
  p[2] = (unsigned char)(v >> 8);  p[3] = (unsigned char)v;
}

/* One row: PackBits-style runs of whole pixels (bpp bytes each). */
static size_t encode_row(const unsigned char *row, unsigned n, unsigned bpp, unsigned char *out) {
  unsigned char *o = out;
  unsigned i = 0;
#define PX(k) (row + (size_t)(k) * bpp)
#define SAME(a, b) (memcmp(PX(a), PX(b), bpp) == 0)
  while (i < n) {
    if (i + 1 >= n) {                       /* lone last pixel */
      *o++ = 0; memcpy(o, PX(i), bpp); o += bpp; i++;
    } else if (SAME(i, i + 1)) {            /* run of equal pixels, up to 128 */
      unsigned j = i + 2;
      while (j < n && j - i < 128 && SAME(j, i)) j++;
      *o++ = (unsigned char)(j - i - 1); memcpy(o, PX(i), bpp); o += bpp; i = j;
    } else {                                /* stretch of differing pixels, up to 128 */
      unsigned j = i + 1;
      while (j < n && j - i < 128 && !(j + 1 < n && SAME(j, j + 1))) j++;
      *o++ = (unsigned char)((257 - (j - i)) & 0xFF);
      memcpy(o, PX(i), (size_t)(j - i) * bpp); o += (size_t)(j - i) * bpp; i = j;
    }
  }
#undef PX
#undef SAME
  return (size_t)(o - out);
}

static void write_page_header(unsigned w, unsigned h, unsigned bpp, unsigned dpi, FILE *out) {
  unsigned char hd[PWG_HEADER_SIZE];
  memset(hd, 0, sizeof hd);
  memcpy(hd, "PwgRaster", 9);
  memcpy(hd + 128, "auto", 4);                       /* MediaType: "auto" in every run seen */
  put_be32(hd + 276, dpi); put_be32(hd + 280, dpi);
  /* page size in points: Brother's own figure from the PPD when known, else rounded to nearest */
  put_be32(hd + 352, g_pts[0] ? g_pts[0] : (w * 72 + dpi / 2) / dpi);
  put_be32(hd + 356, g_pts[1] ? g_pts[1] : (h * 72 + dpi / 2) / dpi);
  put_be32(hd + 372, w); put_be32(hd + 376, h);
  put_be32(hd + 384, 8); put_be32(hd + 388, 8 * bpp);
  put_be32(hd + 392, w * bpp);
  put_be32(hd + 400, bpp == 3 ? 19 : 18);            /* sRGB or sGray */
  put_be32(hd + 420, bpp);
  fwrite(hd, 1, sizeof hd, out);
}

typedef int (*row_fn)(void *ctx, unsigned char *row);

/* Brother turns some paper sizes (Japanese envelopes) upside down. Its exact
 * rule, measured from its output: output row r = input row H - r, where row H
 * counts as row H-1, and every row is mirrored left to right. */
typedef struct { row_fn src; void *ctx; unsigned w, h, bpp, r; unsigned char *page; } turn_ctx;

static int turn_row(void *ctx, unsigned char *row) {
  turn_ctx *t = ctx;
  size_t stride = (size_t)t->w * t->bpp; unsigned x, in;
  if (!t->page) {
    unsigned y;
    if (!(t->page = malloc(stride * t->h))) return 0;
    memset(t->page, 0xFF, stride * t->h);
    for (y = 0; y < t->h; y++) if (!t->src(t->ctx, t->page + stride * y)) break;
  }
  if (t->r >= t->h) return 0;
  in = t->h - t->r; if (in > t->h - 1) in = t->h - 1;
  for (x = 0; x < t->w; x++) memcpy(row + (size_t)x * t->bpp, t->page + stride * in + (size_t)(t->w - 1 - x) * t->bpp, t->bpp);
  t->r++;
  return 1;
}

static int encode_page(unsigned w, unsigned h, unsigned bpp, row_fn next_row, void *ctx, FILE *out) {
  size_t stride = (size_t)w * bpp;
  turn_ctx tc;
  if (g_turn) {
    tc.src = next_row; tc.ctx = ctx; tc.w = w; tc.h = h; tc.bpp = bpp; tc.r = 0; tc.page = NULL;
    next_row = turn_row; ctx = &tc;
  }
  unsigned char *cur = malloc(stride), *nxt = malloc(stride);
  unsigned char *enc = malloc(stride + stride / 64 + 16 + w);
  unsigned y = 0;
  int have_next = 0;
  if (!cur || !nxt || !enc) return -1;
  while (y < h) {
    unsigned same = 1;
    if (have_next) { unsigned char *t = cur; cur = nxt; nxt = t; have_next = 0; }
    else if (!next_row(ctx, cur)) break;
    while (same < g_same_lines && y + same < h) {
      if (!next_row(ctx, nxt)) break;
      if (memcmp(cur, nxt, stride) == 0) same++;
      else { have_next = 1; break; }
    }
    fputc((int)(same - 1), out);
    fwrite(enc, 1, encode_row(cur, w, bpp, enc), out);
    y += same;
  }
  free(cur); free(nxt); free(enc);
  if (g_turn) free(tc.page);
  return 0;
}

/* ------------------------------------------------------------ PPM test mode */
typedef struct { FILE *f; size_t stride; } ppm_ctx;
static int ppm_row(void *c, unsigned char *row) {
  ppm_ctx *p = c; return fread(row, 1, p->stride, p->f) == p->stride;
}

static int ppm_token(FILE *f, char *buf, size_t n) {
  int c; size_t i = 0;
  do { c = fgetc(f); if (c == '#') while (c != '\n' && c != EOF) c = fgetc(f); } while (c == ' ' || c == '\n' || c == '\r' || c == '\t');
  if (c == EOF) return 0;
  while (c != EOF && c != ' ' && c != '\n' && c != '\r' && c != '\t') { if (i + 1 < n) buf[i++] = (char)c; c = fgetc(f); }
  buf[i] = 0; return 1;
}

static int run_ppm(int argc, char *argv[]) {
  const char *ppd = NULL, *opts = NULL, *spec = NULL; int i, first = 1; char tok[32]; header_t h;
  for (i = 2; i + 1 < argc; i += 2) {
    if (!strcmp(argv[i], "--ppd")) ppd = argv[i + 1];
    else if (!strcmp(argv[i], "--opts")) opts = argv[i + 1];
    else if (!strcmp(argv[i], "--set")) spec = argv[i + 1];
  }
  if (header_for(&h, ppd, opts)) { fprintf(stderr, "cannot open PPD %s\n", ppd); return 1; }
  if (spec) header_apply(&h, spec);
  while (ppm_token(stdin, tok, sizeof tok)) {
    unsigned bpp = !strcmp(tok, "P6") ? 3 : !strcmp(tok, "P5") ? 1 : 0, w, ht;
    ppm_ctx c;
    if (!bpp) { fprintf(stderr, "need binary PPM (P6) or PGM (P5)\n"); return 1; }
    ppm_token(stdin, tok, sizeof tok); w = (unsigned)atoi(tok);
    ppm_token(stdin, tok, sizeof tok); ht = (unsigned)atoi(tok);
    ppm_token(stdin, tok, sizeof tok);                 /* maxval; the single whitespace after it is eaten */
    if (first) { header_write(&h, stdout); fputs("RaS2", stdout); first = 0; }
    write_page_header(w, ht, bpp, 300, stdout);
    c.f = stdin; c.stride = (size_t)w * bpp;
    if (encode_page(w, ht, bpp, ppm_row, &c, stdout)) return 1;
  }
  if (!first) fputs("\x1b%-12345X\x1b%-12345X", stdout);
  return 0;
}

/* ------------------------------------------------- reading CUPS raster */
/* macOS renders only the printable area of the sheet. Brother's printers want
 * the whole sheet, so the picture is placed on a white full-size page here. */
typedef struct {
  cups_raster_t *ras; unsigned bytes, bpp;       /* what CUPS gives us */
  unsigned in_w, in_h, full_w, full_h, left, top; /* where it goes on the sheet */
  unsigned y, src_h, rows_read; unsigned char *buf;
} cups_ctx;

static void cups_ctx_init(cups_ctx *c, cups_raster_t *ras, const cups_page_header2_t *hdr) {
  double dpi = hdr->HWResolution[0], pw = hdr->cupsPageSize[0], ph = hdr->cupsPageSize[1];
  if (pw <= 0) pw = hdr->PageSize[0];
  if (ph <= 0) ph = hdr->PageSize[1];
  c->ras = ras; c->bytes = hdr->cupsBytesPerLine; c->bpp = hdr->cupsBitsPerPixel / 8;
  c->in_w = hdr->cupsWidth; c->in_h = hdr->cupsHeight;
  c->full_w = (unsigned)(pw * dpi / 72.0 + 0.5); c->full_h = (unsigned)(ph * dpi / 72.0 + 0.5);
  if (g_dots[0] && dpi == 300) { c->full_w = g_dots[0]; c->full_h = g_dots[1]; }   /* Brother's exact sheet */
  /* never grow the sheet to fit: crop what macOS gave if it is larger */
  if (c->in_w > c->full_w) c->in_w = c->full_w;
  if (c->in_h > c->full_h) c->in_h = c->full_h;
  c->left = (unsigned)(hdr->cupsImagingBBox[0] * dpi / 72.0 + 0.5);
  c->top = (unsigned)((ph - hdr->cupsImagingBBox[3]) * dpi / 72.0 + 0.5);
  if (hdr->cupsImagingBBox[3] <= 0) { c->left = (c->full_w - c->in_w) / 2; c->top = (c->full_h - c->in_h) / 2; }
  if (c->left + c->in_w > c->full_w) c->left = c->full_w - c->in_w;
  if (c->top + c->in_h > c->full_h) c->top = c->full_h - c->in_h;
  c->y = 0; c->rows_read = 0; c->src_h = hdr->cupsHeight; c->buf = malloc(c->bytes);
}

static int cups_row(void *ctx, unsigned char *row) {
  cups_ctx *c = ctx;
  if (c->y >= c->full_h) {                /* drain rows macOS sent beyond the sheet */
    while (c->rows_read < c->src_h && cupsRasterReadPixels(c->ras, c->buf, c->bytes) == c->bytes) c->rows_read++;
    return 0;
  }
  memset(row, 0xFF, (size_t)c->full_w * c->bpp);
  if (c->y >= c->top && c->y < c->top + c->in_h) {
    if (cupsRasterReadPixels(c->ras, c->buf, c->bytes) != c->bytes) return 0;
    c->rows_read++;
    memcpy(row + (size_t)c->left * c->bpp, c->buf, (size_t)c->in_w * c->bpp);
  }
  c->y++;
  return 1;
}

/* --dump-ppm: CUPS raster on stdin to plain PPM/PGM pages on stdout (tests only). */
static int dump_ppm(const char *ppd, const char *opts) {
  cups_raster_t *ras = cupsRasterOpen(0, CUPS_RASTER_READ);
  cups_page_header2_t hdr; header_t h;
  if (!ras) return 1;
  if (ppd && header_for(&h, ppd, opts)) return 1;   /* same sheet geometry as the filter */
  while (cupsRasterReadHeader2(ras, &hdr)) {
    cups_ctx c; unsigned char *row;
    cups_ctx_init(&c, ras, &hdr);
    row = malloc((size_t)c.full_w * c.bpp);
    fprintf(stderr, "macOS gave %ux%u dots, %u bits/pixel; placed at (%u,%u) on a %ux%u sheet\n",
            hdr.cupsWidth, hdr.cupsHeight, hdr.cupsBitsPerPixel, c.left, c.top, c.full_w, c.full_h);
    printf("%s\n%u %u\n255\n", c.bpp == 3 ? "P6" : "P5", c.full_w, c.full_h);
    while (cups_row(&c, row)) fwrite(row, 1, (size_t)c.full_w * c.bpp, stdout);
    free(row); free(c.buf);
  }
  cupsRasterClose(ras);
  return 0;
}

/* --------------------------------------------------------------- CUPS mode */

int main(int argc, char *argv[]) {
  int fd = 0, first = 1, page = 0;
  cups_raster_t *ras; cups_page_header2_t hdr; header_t h;

  if (argc >= 2 && !strcmp(argv[1], "--ppm")) return run_ppm(argc, argv);
  if (argc >= 2 && !strcmp(argv[1], "--dump-ppm")) return dump_ppm(argc >= 3 ? argv[2] : NULL, argc >= 4 ? argv[3] : "");
  if (argc >= 3 && !strcmp(argv[1], "--header")) {
    if (header_for(&h, argv[2], argc >= 4 ? argv[3] : "")) { fprintf(stderr, "cannot open PPD %s\n", argv[2]); return 1; }
    header_write(&h, stdout); return 0;
  }
  if (argc >= 7 && !strcmp(argv[1], "--pwg")) {      /* --pwg ppd opts width height bytes-per-pixel */
    if (header_for(&h, argv[2], argv[3])) return 1;
    write_page_header((unsigned)atoi(argv[4]), (unsigned)atoi(argv[5]), (unsigned)atoi(argv[6]), 300, stdout); return 0;
  }
  if (argc < 6 || argc > 7) { fprintf(stderr, "Usage: %s job user title copies options [file]\n", argv[0]); return 1; }
  if (argc == 7 && (fd = open(argv[6], O_RDONLY)) < 0) { perror("ERROR: cannot open raster file"); return 1; }

  header_for(&h, getenv("PPD"), argv[5]);
  if (!(ras = cupsRasterOpen(fd, CUPS_RASTER_READ))) { fputs("ERROR: cannot read raster\n", stderr); return 1; }
  while (cupsRasterReadHeader2(ras, &hdr)) {
    unsigned bpp = hdr.cupsBitsPerPixel / 8;
    cups_ctx c;
    if (hdr.cupsBitsPerColor != 8 || (bpp != 3 && bpp != 1)) {
      fputs("ERROR: need 8-bit RGB or grey raster\n", stderr); return 1;
    }
    if (first) { header_write(&h, stdout); fputs("RaS2", stdout); first = 0; }
    cups_ctx_init(&c, ras, &hdr);
    write_page_header(c.full_w, c.full_h, bpp, hdr.HWResolution[0], stdout);
    if (encode_page(c.full_w, c.full_h, bpp, cups_row, &c, stdout)) return 1;
    free(c.buf);
    fprintf(stderr, "PAGE: %d 1\n", ++page);
  }
  if (!first) fputs("\x1b%-12345X\x1b%-12345X", stdout);
  cupsRasterClose(ras);
  if (fd) close(fd);
  return first ? 1 : 0;
}
