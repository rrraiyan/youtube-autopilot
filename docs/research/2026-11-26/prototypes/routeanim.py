"""Minimal route animation: Natural Earth land + searoute polyline -> mp4 via PIL frames piped to ffmpeg."""
import json, math, subprocess, sys, time
import searoute as sr
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SECS = 1920, 1080, 30, 6
LAND = sys.argv[1]; OUT = sys.argv[2]
def merc(lon, lat):  # Web-Mercator-ish, clipped
    lat = max(min(lat, 80), -80)
    return lon, math.degrees(math.log(math.tan(math.pi/4 + math.radians(lat)/2)))

def make_view(coords, pad=0.15):
    pts = [merc(*c) for c in coords]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    dx, dy = (x1-x0)*pad+5, (y1-y0)*pad+5
    x0, x1, y0, y1 = x0-dx, x1+dx, y0-dy, y1+dy
    s = min(W/(x1-x0), H/(y1-y0))             # uniform scale, centred
    ox = (W-(x1-x0)*s)/2 - x0*s; oy = (H-(y1-y0)*s)/2
    return lambda lon, lat: (merc(lon, lat)[0]*s+ox, H-((merc(lon, lat)[1]-y0)*s+oy))

def draw_land(d, proj, geo):
    for f in geo["features"]:
        g = f["geometry"]; polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            d.polygon([proj(*p) for p in poly[0]], fill=(52, 64, 82))
            for hole in poly[1:]:
                d.polygon([proj(*p) for p in hole], fill=(14, 26, 44))

o, dst = [121.47, 31.23], [4.48, 51.92]       # Shanghai -> Rotterdam (lon, lat)
t0 = time.time()
route = sr.searoute(o, dst, units="naut", restrictions=["northwest"])
coords = route.geometry.coordinates
proj = make_view(coords)
base = Image.new("RGB", (W, H), (14, 26, 44)); bd = ImageDraw.Draw(base)
draw_land(bd, proj, json.load(open(LAND)))
for name, p in (("Shanghai", o), ("Rotterdam", dst)):
    x, y = proj(*p); bd.ellipse([x-9, y-9, x+9, y+9], fill=(255, 200, 60)); bd.text((x+14, y-8), name, fill="white")
print("route+base %.2fs, %d pts, %.0f nm" % (time.time()-t0, len(coords), route.properties["length"]))
# cumulative-length easing
px = [proj(*c) for c in coords]
seg = [math.dist(px[i], px[i+1]) for i in range(len(px)-1)]; tot = sum(seg)
ff = subprocess.Popen(["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),
    "-i","-","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",OUT], stdin=subprocess.PIPE)
n = FPS*SECS; t1 = time.time()
for k in range(n):
    u = k/(n-1); u = u*u*(3-2*u)               # smoothstep
    target = u*tot; pts = [px[0]]; acc = 0
    for i, sl in enumerate(seg):
        if acc+sl >= target:
            f = (target-acc)/sl if sl else 0
            pts.append((px[i][0]+(px[i+1][0]-px[i][0])*f, px[i][1]+(px[i+1][1]-px[i][1])*f)); break
        pts.append(px[i+1]); acc += sl
    fr = base.copy(); d = ImageDraw.Draw(fr)
    if len(pts) > 1: d.line(pts, fill=(255, 90, 70), width=5, joint="curve")
    x, y = pts[-1]; d.ellipse([x-10, y-10, x+10, y+10], fill="white")
    ff.stdin.write(fr.tobytes())
ff.stdin.close(); ff.wait()
print("frames %.1fs for %d frames" % (time.time()-t1, n))
