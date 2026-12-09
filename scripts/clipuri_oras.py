#!/usr/bin/env python3
"""Clipul pe oraș, generat pe server (fără browser).

Pune peste clipul fără text (din fișa producției) textele orașului: data, orașul și sala,
exact ca generatorul din aplicația BDevents Organizare (sablon.clipuri[id].momente):
italic, scris literă cu literă, „arc” la intrare, umbră, rânduri care se micșorează sau se rup.

Folosire:
  python3 clipuri_oras.py --eveniment ev.json --productie prod.json [--sala sala.json] \
      --clip-id ID --video fara_text.mp4 --font Anton.ttf --out clip.mp4
  (ev.json / prod.json / sala.json = documentele din platformă, ca JSON)
  --cadru 5.0 --png test.png  scrie doar un cadru, pentru verificare
"""
import argparse, json, math, subprocess, sys, unicodedata
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

LUNI = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august',
        'septembrie', 'octombrie', 'noiembrie', 'decembrie']
W, H, FPS = 1080, 1920, 30


def fara_dia(s):
    s = unicodedata.normalize('NFD', s or '')
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return s.replace('ș', 's').replace('ş', 's').replace('Ș', 'S').replace('Ş', 'S').replace('ț', 't').replace('ţ', 't').replace('Ț', 'T').replace('Ţ', 'T')


def texte(ev, prod, sala):
    sala = sala or {}
    oras = (ev.get('afisOras') or ev.get('oras') or sala.get('oras') or '').strip()
    nsala = (ev.get('afisSala') or sala.get('nume') or ev.get('salaNume') or '').strip()
    y, m, d = (int(x) for x in ev['data'].split('-'))
    data = f'{d} {LUNI[m - 1]}'
    if prod.get('faraDiacritice', True):
        oras, nsala, data = fara_dia(oras), fara_dia(nsala), fara_dia(data)
    mici = (prod.get('sablon') or {}).get('mici') or {}
    up = lambda s, mic: s.lower() if mic else s.upper()
    return {'oras': up(oras, mici.get('mare')), 'data': up(data, mici.get('mare')), 'sala': up(nsala, mici.get('pensula'))}


FONTURI = {'anton': 'Anton-Regular.ttf', 'anton sc': 'AntonSC-Regular.ttf', 'lexend exa': 'LexendExa-ExtraLight.ttf'}
FINAL_IMPLICIT = {'banda': 1407, 'cx': 540, 'lat': 960, 'oras': {'cap': 83, 'jos': 1577}, 'data': {'cap': 79, 'jos': 1721}, 'culoare': '#ffffff',
                  'fundal': '#000000', 'spatiere': 0, 'acoperaDeLa': None, 'anim': .6, 'pas': .2, 'urcare': 40, 'dupaCard': .4}


def font_dupa_nume(nume):
    import os
    f = FONTURI.get((nume or 'Anton SC').strip().lower())
    if not f:
        sys.exit(f'Nu am fișierul fontului „{nume}” (pune-l în fonts/ sau dă --font)')
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fonts', f)


class Font:
    def __init__(self, path, model='HEBRUARI'):
        self.path = path
        self.cache = {}
        f = self.get(100)
        self.rap = -f.getbbox(model, anchor='ls')[1] / 100  # ca raportMaj din aplicație

    def get(self, px):
        k = round(px * 4) / 4
        if k not in self.cache:
            self.cache[k] = ImageFont.truetype(self.path, k)
        return self.cache[k]


def latime(F, r, px, ls):
    """lățimea ca measureText cu letterSpacing (spațiere și după ultima literă)"""
    return F.get(px).getlength(r) + len(r) * ls * px


def umbrit(masca, m):
    """strat RGBA: umbra (blur, deplasare) + textul alb"""
    if m.get('umbra') is False:
        sh = None
    else:
        col = m.get('umbraCuloare', 'rgba(0,0,0,.85)')
        a = float(col.split(',')[-1].strip(' )')) if col.startswith('rgba') else 1.0
        bl = m.get('umbraBlur', 5)
        sh = masca.filter(ImageFilter.GaussianBlur(bl / 2)) if bl else masca
        sh = sh.point(lambda v: int(v * a))
        dx, dy = int(round(m.get('umbraX', 7))), int(round(m.get('umbraY', 7)))
        sh = sh.transform(sh.size, Image.AFFINE, (1, 0, -dx, 0, 1, -dy))
    out = Image.new('RGBA', masca.size, (0, 0, 0, 0))
    if sh is not None:
        out.paste((0, 0, 0, 255), (0, 0), sh)
    culoare = m.get('culoare', '#ffffff')
    alb = Image.new('RGBA', masca.size, culoare)
    out.alpha_composite(Image.merge('RGBA', (*alb.split()[:3], masca)))
    return out


def masca_text(F, px, ls, k, piese):
    """piese = [(text, x_stânga, linia_de_bază)] -> mască L pe tot cadrul, înclinată în jurul bazei fiecărui rând"""
    tot = Image.new('L', (W, H), 0)
    font = F.get(px)
    for txt, x0, b in piese:
        strat = Image.new('L', (W, H), 0)
        d = ImageDraw.Draw(strat)
        x = x0
        for ch in txt:
            d.text((x, b), ch, font=font, fill=255, anchor='ls')
            x += font.getlength(ch) + ls * px
        if k:
            strat = strat.transform((W, H), Image.AFFINE, (1, k, -k * b, 0, 1, 0), resample=Image.BICUBIC)
        tot = ImageChops.lighter(tot, strat)
    return tot


def pregateste(m, T, F):
    t = m.get('text', '').replace('{ORAS}', T['oras']).replace('{DATA}', T['data']).replace('{SALA}', T['sala'])
    lat, ls, k = m.get('lat', 960), m.get('ls', -0.032), m.get('inclinare', 0) or 0
    R = [r.strip() for r in t.split('\n') if r.strip()]
    lw = lambda r, px: latime(F, r, px, ls) - ls * px + k * px * F.rap
    px = m.get('cap', 130) / F.rap
    w = max(lw(r, px) for r in R)
    if m.get('rupe') and len(R) == 1 and w * m.get('rupeLa', .8) > lat and ' ' in R[0]:
        cuv = R[0].split(' ')
        best = min(((max(lw(' '.join(cuv[:i]), px), lw(' '.join(cuv[i:]), px)), [' '.join(cuv[:i]), ' '.join(cuv[i:])]) for i in range(1, len(cuv))), key=lambda z: z[0])
        R = best[1]
        px *= m.get('rupeCap', .8)
        w = max(lw(r, px) for r in R)
    if w > lat:
        px *= lat / w
    cap = px * F.rap
    pas = cap * m['pas'] if m.get('pas') else cap + m.get('spatiu', cap * .22)
    cx = m.get('cx', 540)
    if m.get('jos') is not None:
        baze = [m['jos'] - (len(R) - 1 - i) * pas for i in range(len(R))]
    else:
        baze = [m.get('cy', 1224) - ((len(R) - 1) * pas + cap) / 2 + cap + i * pas for i in range(len(R))]
    P = {'m': m, 'cap': cap, 'px': px, 'k': k}
    if m.get('scriere'):
        litere = []
        font = F.get(px)
        for r, b in zip(R, baze):
            x0 = cx - latime(F, r, px, ls) / 2
            x = x0
            for ch in r:
                litere.append((ch, x, b))
                x += font.getlength(ch) + ls * px
        sprite = []
        for ch, x, b in litere:
            if ch == ' ':
                sprite.append(None)
                continue
            st = umbrit(masca_text(F, px, ls, k, [(ch, x, b)]), m)
            bb = st.getbbox()
            sprite.append((st.crop(bb), bb, (x, b - cap / 2)) if bb else None)
        P['litere'] = sprite
    else:
        piese = [(r, cx - latime(F, r, px, ls) / 2, b) for r, b in zip(R, baze)]
        st = umbrit(masca_text(F, px, ls, k, piese), m)
        bb = st.getbbox()
        P['sprite'] = (st.crop(bb), bb) if bb else None
        P['centru'] = (cx, (baze[0] - cap + baze[-1]) / 2)
    return P


def lipeste(cadru, img, bb, sc, ancora, alfa):
    if alfa <= 0.002:
        return
    if abs(sc - 1) > 1e-3:
        w, h = img.size
        nw, nh = max(1, round(w * sc)), max(1, round(h * sc))
        img = img.resize((nw, nh), Image.BICUBIC)
        ax, ay = ancora
        x0 = ax + (bb[0] - ax) * sc
        y0 = ay + (bb[1] - ay) * sc
    else:
        x0, y0 = bb[0], bb[1]
    if alfa < 0.999:
        a = img.split()[3].point(lambda v: int(v * alfa))
        img = img.copy()
        img.putalpha(a)
    x0, y0 = int(round(x0)), int(round(y0))
    l, t = max(0, -x0), max(0, -y0)
    r, b = min(img.width, W - x0), min(img.height, H - y0)
    if r > l and b > t:
        cadru.alpha_composite(img.crop((l, t, r, b)), (x0 + l, y0 + t))


def pregateste_final(prod, cfg, T):
    """finalul clipurilor de tip Face 2 Face: o bandă neagră jos, cu orașul și data care urcă pe rând"""
    sab = prod.get('sablon') or {}
    F = {**FINAL_IMPLICIT, **(sab.get('final') or {})}
    card = cfg.get('card')
    if card is not None:
        fin = card + F.get('dupaCard', .4)
    elif prod.get('clipFinalDeLa') not in (None, ''):
        fin = float(prod['clipFinalDeLa'])
    else:
        return None
    acopera = card - .03 if card is not None else (F.get('acoperaDeLa') if F.get('acoperaDeLa') is not None else fin)
    font = Font(font_dupa_nume(prod.get('fontFinal') or 'Lexend Exa'), 'HEBRUARI27')
    linii = []
    for t, L in ((T['oras'], F['oras']), (T['data'], F['data'])):
        if not t:
            continue
        px = L['cap'] / font.rap
        w = latime(font, t, px, F['spatiere'])
        if w > F['lat']:
            px *= F['lat'] / w
            w = latime(font, t, px, F['spatiere'])
        m = Image.new('L', (W, H), 0)
        d = ImageDraw.Draw(m)
        x = F['cx'] - w / 2
        fo = font.get(px)
        for ch in t:
            d.text((x, L['jos']), ch, font=fo, fill=255, anchor='ls')
            x += fo.getlength(ch) + F['spatiere'] * px
        strat = Image.new('RGBA', (W, H), F['culoare'])
        strat.putalpha(m)
        top = max(F['banda'], L['jos'] - L['cap'] - 30)
        jos = min(H, L['jos'] + 40)
        linii.append((strat.crop((0, top, W, jos)), top))
    return {'F': F, 'fin': fin, 'acopera': acopera, 'linii': linii}


def stare_final(Fin, t):
    if not Fin or t < Fin['acopera']:
        return None
    F = Fin['F']
    qs = tuple(round(usor((t - Fin['fin'] - i * F['pas']) / F['anim']), 3) if t >= Fin['fin'] else 0 for i in range(len(Fin['linii'])))

    def des(c):
        banda = Image.new('RGBA', (W, H - F['banda']), F['fundal'])
        c.alpha_composite(banda, (0, F['banda']))
        for (img, top), q in zip(Fin['linii'], qs):
            if q <= 0:
                continue
            y = top + (1 - q) * F['urcare']
            im = img
            if q < .999:
                im = img.copy()
                im.putalpha(img.split()[3].point(lambda v: int(v * q)))
            yy = int(round(y))
            dec = max(0, F['banda'] - yy)  # nu iese din bandă
            if dec < im.height and yy + dec < H:
                c.alpha_composite(im.crop((0, dec, W, min(im.height, H - yy))), (0, yy + dec))
    return ('F', qs), des


def usor(x):
    x = max(0, min(1, x))
    return 1 - (1 - x) ** 3


def stare(P, t):
    """ce desenează momentul la secunda t; None = nimic; altfel o cheie (pentru cache) și o funcție de desen"""
    m = P['m']
    dela, pana = m['dela'], m.get('pana') or 1e9
    if t < dela or t >= pana:
        return None
    ies = max(.001, m.get('iesire', .25))
    intr = max(.001, m.get('intrare', .25))
    tau = t - dela
    fa = min(1, (pana - t) / ies)
    if 'litere' in P:
        dt, an = m['scriere'], m.get('scriereAnim', .08)
        st = []
        for i, s in enumerate(P['litere']):
            q = (tau - i * dt) / an
            if q <= 0 or s is None:
                continue
            st.append((i, round(min(1, q), 3), round(.55 + .45 * usor(q), 3)))
        key = ('L', tuple(st), round(fa, 3))

        def des(c):
            for i, a, sc in st:
                img, bb, anc = P['litere'][i]
                lipeste(c, img, bb, sc, anc, a * fa)
        return key, des
    if P['sprite'] is None:
        return None
    if m.get('arc'):
        a = min(1, tau / m.get('arcFade', .05), (pana - t) / ies)
        A, d, w = m.get('arcA', .6), m.get('arcD', .07), m.get('arcW', 45)
        k = 1 - A * math.exp(-tau / d) * math.cos(w * tau)
    else:
        a = min(1, tau / intr, (pana - t) / ies)
        k = (1 + m['zoom'] * tau / (pana - dela) if m.get('zoom') else 1) * (0.92 + 0.08 * usor(tau / intr) if m.get('pop') else 1)
    a, k = round(max(0, a), 3), round(k, 4)
    if abs(k - 1) < 0.002:
        k = 1

    def des(c):
        img, bb = P['sprite']
        lipeste(c, img, bb, k, P['centru'], a)
    return ('S', a, k), des


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--eveniment', required=True)
    ap.add_argument('--productie', required=True)
    ap.add_argument('--sala')
    ap.add_argument('--clip-id', required=True)
    ap.add_argument('--video', required=True)
    ap.add_argument('--font', help='fontul mare al producției (fontMareFisier); fără el se ia din fonts/ după nume')
    ap.add_argument('--out')
    ap.add_argument('--crf', default='18')
    ap.add_argument('--index', type=int, default=1, help='al câtelea clip al producției (1, 2, ...), pentru numele fișierului')
    ap.add_argument('--cadru', type=float)
    ap.add_argument('--png')
    a = ap.parse_args()
    ev = json.load(open(a.eveniment))
    prod = json.load(open(a.productie))
    sala = json.load(open(a.sala)) if a.sala else None
    sab = prod.get('sablon') or {}
    cfg = (sab.get('clipuri') or {}).get(a.clip_id) or {}
    momente = cfg.get('momente') or sab.get('momente') or []
    if not momente:
        sys.exit(f'Clipul {a.clip_id} nu are setări (sablon.clipuri[id].momente sau sablon.momente)')
    T = texte(ev, prod, sala)
    F = Font(a.font or font_dupa_nume(prod.get('fontMare') or 'Anton SC'))
    M = [pregateste(m, T, F) for m in momente if not m.get('daca') or (m['daca'] == 'sala' and T['sala'])]
    FIN = pregateste_final(prod, cfg, T)

    def cadru(t, cache={}):
        st = [s for s in (stare(P, t) for P in M) if s] + [s for s in [stare_final(FIN, t)] if s]
        key = tuple(s[0] for s in st)
        if key not in cache:
            c = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            for _, des in st:
                des(c)
            cache.clear() if len(cache) > 40 else None
            cache[key] = c.tobytes()
        return cache[key]

    if a.cadru is not None:
        fundal = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(a.cadru), '-i', a.video, '-frames:v', '1', '-vf', f'scale={W}:{H}', '-pix_fmt', 'rgba', '-f', 'rawvideo', '-'], capture_output=True).stdout
        img = Image.frombytes('RGBA', (W, H), fundal)
        img.alpha_composite(Image.frombytes('RGBA', (W, H), cadru(a.cadru)))
        img.convert('RGB').save(a.png)
        return
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.video], capture_output=True, text=True).stdout.strip())
    n = int(round(dur * FPS))
    are_sunet = bool(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index', '-of', 'csv=p=0', a.video], capture_output=True, text=True).stdout.strip())
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', a.video, '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
           '-filter_complex', f'[0:v]scale={W}:{H},fps={FPS},format=yuv420p[b];[b][1:v]overlay=0:0:format=auto:eof_action=repeat,format=yuv420p[v]',
           '-map', '[v]'] + (['-map', '0:a', '-c:a', 'aac', '-b:a', '192k'] if are_sunet else []) + \
          ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', a.crf, '-profile:v', 'high', '-movflags', '+faststart', '-t', f'{dur:.3f}', a.out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(n):
            p.stdin.write(cadru(i / FPS))
    except BrokenPipeError:
        pass
    p.stdin.close()
    if p.wait():
        sys.exit('ffmpeg a eșuat')
    y, mo, d = (int(x) for x in ev['data'].split('-'))
    import re
    nume = f"Clip {a.index} - {(prod.get('numeBilete') or prod.get('nume') or '').strip()} - {fara_dia(ev.get('afisOras') or ev.get('oras') or '')} {d} {LUNI[mo - 1][:3]}.mp4"
    nume = re.sub(r'\s+', ' ', re.sub(r'[^\w ._-]+', ' ', nume))
    print(json.dumps({'out': a.out, 'nume': nume, 'durata': dur, 'texte': T}, ensure_ascii=False))


if __name__ == '__main__':
    main()
