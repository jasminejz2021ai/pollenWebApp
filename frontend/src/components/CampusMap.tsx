import { useEffect, useRef, useMemo, useState, useCallback } from 'react';
import {
  MapContainer, ImageOverlay, Polygon, Popup, Polyline,
  useMap, useMapEvents, ZoomControl, Tooltip, Marker,
} from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import '@geoman-io/leaflet-geoman-free';
import '@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css';
import TestModePanel from './TestModePanel';
import type { HeatmapResponse, FloraItem, Building, Campus, TestParams, WindFieldResponse } from '../utils/api';
import { API_BASE, fetchWindField } from '../utils/api';

interface CampusMapProps {
  heatmap: HeatmapResponse | null;
  flora: FloraItem[];
  buildings: Building[];
  campus: Campus | null;
  onTreeSelect: (tree: FloraItem) => void;
  testEnabled: boolean;
  testParams: TestParams;
  onTestToggle: (enabled: boolean) => void;
  onTestChange: (params: TestParams) => void;
}

const CAMPUS_CENTER: [number, number] = [37.4012, -122.1340];

// Geographic extent of the satellite background image. This is the single
// source of truth: the map must never display an area larger than this, so we
// clamp panning to these bounds and compute a minZoom that keeps the image
// filling the viewport (no black/empty borders when zoomed out).
const SATELLITE_BOUNDS: [[number, number], [number, number]] = [
  [37.3988, -122.1372],
  [37.4038, -122.1300],
];

const METERS_PER_DEG_LAT = 111320;

// Build a rotated rectangle footprint from center, width (E-W, m), length
// (N-S, m), and rotation (degrees clockwise). Returns closed [lat,lng] ring.
function rotatedRect(
  lat: number, lng: number, width_m: number, length_m: number, angle_deg: number,
): [number, number][] {
  const mLat = METERS_PER_DEG_LAT;
  const mLng = METERS_PER_DEG_LAT * Math.cos((lat * Math.PI) / 180);
  const hw = width_m / 2;
  const hl = length_m / 2;
  const a = (angle_deg * Math.PI) / 180;
  const cos = Math.cos(a), sin = Math.sin(a);
  // Local corners (x=E, y=N) before rotation
  const corners: [number, number][] = [
    [-hw, -hl], [hw, -hl], [hw, hl], [-hw, hl],
  ];
  const ring = corners.map(([x, y]) => {
    const rx = x * cos - y * sin;
    const ry = x * sin + y * cos;
    return [lat + ry / mLat, lng + rx / mLng] as [number, number];
  });
  ring.push(ring[0]);
  return ring;
}

// Approximate a tree canopy as a regular polygon (circle) of a given radius.
function circlePolygon(
  lat: number, lng: number, radius_m: number, segments = 16,
): [number, number][] {
  const mLat = METERS_PER_DEG_LAT;
  const mLng = METERS_PER_DEG_LAT * Math.cos((lat * Math.PI) / 180);
  const ring: [number, number][] = [];
  for (let k = 0; k < segments; k++) {
    const t = (k / segments) * 2 * Math.PI;
    const rx = radius_m * Math.cos(t);
    const ry = radius_m * Math.sin(t);
    ring.push([lat + ry / mLat, lng + rx / mLng]);
  }
  ring.push(ring[0]);
  return ring;
}
const CAMPUS_BOUNDARY: [number, number][] = [
  [37.398454, -122.135770],
  [37.401159, -122.129970],
  [37.405146, -122.131830],
  [37.402441, -122.137630],
  [37.398454, -122.135770],
];

interface DetectedFeature {
  lat: number;
  lng: number;
  polygon: [number, number][];
  type: 'tree' | 'building';
  radius_m?: number;
  width_m?: number;
  height_m?: number;
  length_m?: number;
  angle_deg?: number;
  name?: string;
  floors?: number;
  species_key?: string;
}

const SPECIES_INFO: Record<string, { name: string; scientific: string; family: string; potency: number }> = {
  palm: { name: "Canary Island Date Palm", scientific: "Phoenix canariensis", family: "Arecaceae", potency: 3.0 },
  valley_oak: { name: "Valley Oak", scientific: "Quercus lobata", family: "Fagaceae", potency: 4.5 },
  coast_live_oak: { name: "Coast Live Oak", scientific: "Quercus agrifolia", family: "Fagaceae", potency: 4.0 },
  redwood: { name: "Coast Redwood", scientific: "Sequoia sempervirens", family: "Cupressaceae", potency: 2.5 },
  cedar: { name: "Cedar", scientific: "Cedrus spp.", family: "Pinaceae", potency: 3.0 },
  eucalyptus: { name: "Eucalyptus", scientific: "Eucalyptus spp.", family: "Myrtaceae", potency: 2.0 },
  pine: { name: "Pine", scientific: "Pinus spp.", family: "Pinaceae", potency: 2.0 },
  chinese_elm: { name: "Chinese Elm", scientific: "Ulmus parvifolia", family: "Ulmaceae", potency: 3.0 },
  sycamore: { name: "Western Sycamore", scientific: "Platanus racemosa", family: "Platanaceae", potency: 3.5 },
  olive: { name: "Olive", scientific: "Olea europaea", family: "Oleaceae", potency: 5.0 },
  perennial_grass: { name: "Turf Grass", scientific: "Poaceae spp.", family: "Poaceae", potency: 4.0 },
  other: { name: "Other / Unknown", scientific: "—", family: "—", potency: 3.0 },
};

// Species offered in the tree editor dropdown (the genera the detector
// assigns), plus an "Other" catch-all for anything the user wants to reclassify.
const SPECIES_OPTIONS: string[] = [
  'coast_live_oak', 'valley_oak', 'redwood', 'cedar', 'sycamore', 'pine', 'chinese_elm', 'palm', 'olive', 'eucalyptus', 'other',
];

function HeatmapOverlay({ heatmap, visible, bounds, buildings }: { heatmap: HeatmapResponse | null; visible: boolean; bounds: [[number, number], [number, number]]; buildings: DetectedFeature[] }) {
  const map = useMap();
  const overlayRef = useRef<L.ImageOverlay | null>(null);

  useEffect(() => {
    if (overlayRef.current) { map.removeLayer(overlayRef.current); overlayRef.current = null; }
    if (!visible || !heatmap) return;
    const hasGrid = !!(heatmap.grid && heatmap.grid.weights?.length);
    if (!hasGrid && !heatmap.points.length) return;

    const grid = heatmap.grid;
    const llBounds = grid
      ? L.latLngBounds([grid.south, grid.west], [grid.north, grid.east])
      : L.latLngBounds(bounds);
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const south = llBounds.getSouth(), north = llBounds.getNorth();
    const west = llBounds.getWest(), east = llBounds.getEast();

    if (grid) {
      const ny = grid.weights.length;
      const nx = grid.weights[0]?.length || 0;
      canvas.width = nx;
      canvas.height = ny;
      const img = ctx.createImageData(nx, ny);
      for (let i = 0; i < ny; i++) {
        const row = grid.weights[ny - 1 - i]; // grid y increases north; canvas y increases down
        for (let j = 0; j < nx; j++) {
          const w = row[j];
          if (w <= 0) continue;
          const off = (i * nx + j) * 4;
          let r: number, g: number, b: number, a: number;
          if (w > 0.7) {
            r = 220; g = 38; b = 38; a = Math.round(150 + (w - 0.7) * 120);
          } else if (w > 0.3) {
            r = 249; g = 115; b = 22; a = Math.round(90 + (w - 0.3) * 120);
          } else {
            r = 250; g = 204; b = 21; a = Math.round(40 + w * 120);
          }
          img.data[off] = r;
          img.data[off + 1] = g;
          img.data[off + 2] = b;
          img.data[off + 3] = a;
        }
      }
      ctx.putImageData(img, 0, 0);
    } else {
      canvas.width = 500;
      canvas.height = 500;
      heatmap.points.forEach((p) => {
        const px = ((p.lng - west) / (east - west)) * 500;
        const py = ((north - p.lat) / (north - south)) * 500;
        const radius = 20 + p.weight * 22;
        const gradient = ctx.createRadialGradient(px, py, 0, px, py, radius);
        if (p.weight > 0.7) {
          gradient.addColorStop(0, 'rgba(220, 38, 38, 0.6)');
          gradient.addColorStop(0.4, 'rgba(249, 115, 22, 0.35)');
          gradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
        } else if (p.weight > 0.3) {
          gradient.addColorStop(0, 'rgba(249, 115, 22, 0.4)');
          gradient.addColorStop(0.5, 'rgba(250, 204, 21, 0.2)');
          gradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
        } else {
          gradient.addColorStop(0, 'rgba(250, 204, 21, 0.2)');
          gradient.addColorStop(0.6, 'rgba(34, 197, 94, 0.1)');
          gradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
        }
        ctx.beginPath(); ctx.fillStyle = gradient;
        ctx.arc(px, py, radius, 0, Math.PI * 2); ctx.fill();
      });
    }

    // Punch out building footprints: no outdoor pollen exposure at breathing
    // height inside a building. Clearing here prevents neighboring points'
    // radial gradients from bleeding color over the rooftops.
    if (buildings && buildings.length) {
      ctx.save();
      ctx.globalCompositeOperation = 'destination-out';
      ctx.fillStyle = 'rgba(0,0,0,1)';
      for (const b of buildings) {
        const poly = b.polygon as [number, number][];
        if (!poly || poly.length < 3) continue;
        ctx.beginPath();
        poly.forEach(([lat, lng], i) => {
          const bx = ((lng - west) / (east - west)) * canvas.width;
          const by = ((north - lat) / (north - south)) * canvas.height;
          if (i === 0) ctx.moveTo(bx, by); else ctx.lineTo(bx, by);
        });
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    }

    const overlay = L.imageOverlay(canvas.toDataURL(), llBounds, { opacity: 0.7, interactive: false });
    overlay.addTo(map);
    overlayRef.current = overlay;
    return () => { if (overlayRef.current) { map.removeLayer(overlayRef.current); overlayRef.current = null; } };
  }, [heatmap, visible, map, bounds, buildings]);
  return null;
}

function speedColor(speed: number, maxSpeed: number): string {
  const t = Math.max(0, Math.min(1, speed / Math.max(maxSpeed, 0.5)));
  if (t < 0.5) {
    const u = t * 2;
    return `rgb(${Math.round(56 + u * 180)},${Math.round(189 - u * 40)},${Math.round(248 - u * 80)})`;
  }
  const u = (t - 0.5) * 2;
  return `rgb(${Math.round(236)},${Math.round(149 - u * 80)},${Math.round(80 - u * 40)})`;
}

function windMaxSpeed(field: WindFieldResponse): number {
  return field.arrows.reduce((m, a) => Math.max(m, a.speed), 1);
}

function windSpeedGradientCss(maxSpeed: number): string {
  const stops = [0, 0.25, 0.5, 0.75, 1].map((t) =>
    `${speedColor(t * maxSpeed, maxSpeed)} ${Math.round(t * 100)}%`);
  return `linear-gradient(to top, ${stops.join(', ')})`;
}

function pointInBuilding(lat: number, lng: number, buildings: DetectedFeature[]): boolean {
  for (const b of buildings) {
    const poly = b.polygon as [number, number][] | undefined;
    if (!poly || poly.length < 3) continue;
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [yi, xi] = poly[i];
      const [yj, xj] = poly[j];
      const intersect = ((yi > lat) !== (yj > lat)) &&
        (lng < (xj - xi) * (lat - yi) / ((yj - yi) || 1e-12) + xi);
      if (intersect) inside = !inside;
    }
    if (inside) return true;
  }
  return false;
}

function clipLineOutsideBuildings(
  line: { lat: number; lng: number }[],
  buildings: DetectedFeature[],
): [number, number][][] {
  const parts: [number, number][][] = [];
  let cur: [number, number][] = [];
  for (const p of line) {
    if (pointInBuilding(p.lat, p.lng, buildings)) {
      if (cur.length >= 2) parts.push(cur);
      cur = [];
    } else {
      cur.push([p.lat, p.lng]);
    }
  }
  if (cur.length >= 2) parts.push(cur);
  return parts;
}

function WindFlowOverlay({ field, visible, buildings }: { field: WindFieldResponse | null; visible: boolean; buildings: DetectedFeature[] }) {
  if (!visible || !field) return null;
  const maxSpeed = field.arrows.reduce((m, a) => Math.max(m, a.speed), 1);
  const mLat = METERS_PER_DEG_LAT;
  const streamParts = field.streamlines.flatMap((line, i) =>
    clipLineOutsideBuildings(line, buildings).map((positions, j) => (
      <Polyline
        key={`sl-${i}-${j}`}
        positions={positions}
        pathOptions={{ color: '#38bdf8', weight: 1.4, opacity: 0.7, interactive: false }}
      />
    ))
  );

  return (
    <>
      {streamParts}
      {field.arrows.filter((a) => !pointInBuilding(a.lat, a.lng, buildings)).map((a, i) => {
        const mLng = mLat * Math.cos((a.lat * Math.PI) / 180);
        const scale = 8;
        const dlat = (a.v * scale) / mLat;
        const dlng = (a.u * scale) / mLng;
        let end: [number, number] = [a.lat + dlat, a.lng + dlng];
        if (pointInBuilding(end[0], end[1], buildings)) {
          let clipped = false;
          for (let t = 0.7; t >= 0.15; t -= 0.15) {
            const e: [number, number] = [a.lat + dlat * t, a.lng + dlng * t];
            if (!pointInBuilding(e[0], e[1], buildings)) {
              end = e;
              clipped = true;
              break;
            }
          }
          if (!clipped) return null;
        }
        const ang = Math.atan2(dlat, dlng);
        const head = 0.35;
        const left: [number, number] = [
          end[0] - (head * scale / mLat) * Math.sin(ang - 0.45),
          end[1] - (head * scale / mLng) * Math.cos(ang - 0.45),
        ];
        const right: [number, number] = [
          end[0] - (head * scale / mLat) * Math.sin(ang + 0.45),
          end[1] - (head * scale / mLng) * Math.cos(ang + 0.45),
        ];
        const color = speedColor(a.speed, maxSpeed);
        return (
          <Polyline
            key={`ar-${i}`}
            positions={[[a.lat, a.lng], end, left, end, right]}
            pathOptions={{ color, weight: 2, opacity: 0.9, interactive: false }}
          />
        );
      })}
    </>
  );
}

// Ensures the ENTIRE satellite image is always visible. It computes the zoom
// at which SATELLITE_BOUNDS fully fits inside the map container, enforces that
// as the maximum zoom-out (minZoom), and recomputes on resize. Any leftover
// margin (when the window aspect differs from the image) is covered by the
// map container's background color rather than a black band.
function FitImageBounds({ bounds }: { bounds: [[number, number], [number, number]] }) {
  const map = useMap();

  useEffect(() => {
    const llBounds = L.latLngBounds(bounds);

    const applyFill = () => {
      // Container must have its real size before getBoundsZoom is meaningful.
      map.invalidateSize({ animate: false });
      const fitZoom = map.getBoundsZoom(llBounds, false);
      const fillZoom = map.getBoundsZoom(llBounds, true);
      map.setMinZoom(fitZoom);
      // Recenter on the image and zoom so it covers the full viewport (no
      // black strips). Applied repeatedly during the settle window below so a
      // still-sizing container on first load can't leave the image too small.
      map.setView(llBounds.getCenter(), fillZoom, { animate: false });
    };

    // Apply immediately when ready, then again across a short settle window to
    // catch the container reaching its final size on first load (the cause of
    // the black strips that appeared on the default campus).
    map.whenReady(applyFill);
    const raf = requestAnimationFrame(applyFill);
    const timers = [50, 150, 400, 800].map((ms) => setTimeout(applyFill, ms));

    // After the settle window, stop force-centering so the user can pan/zoom
    // freely; only enforce the zoom-out floor on later resizes.
    const onResize = () => {
      map.invalidateSize({ animate: false });
      const fitZoom = map.getBoundsZoom(llBounds, false);
      const fillZoom = map.getBoundsZoom(llBounds, true);
      map.setMinZoom(fitZoom);
      if (map.getZoom() < fillZoom) {
        map.setView(llBounds.getCenter(), fillZoom, { animate: false });
      }
    };
    const resizeTimer = setTimeout(() => map.on('resize', onResize), 900);

    return () => {
      cancelAnimationFrame(raf);
      timers.forEach(clearTimeout);
      clearTimeout(resizeTimer);
      map.off('resize', onResize);
    };
  }, [map, bounds]);

  return null;
}

// In "add building" mode, a map click places a new building centered at the
// clicked point. Disabled otherwise so normal clicks (popups) still work.
function AddBuildingHandler({
  active, onAdd,
}: { active: boolean; onAdd: (lat: number, lng: number) => void }) {
  useMapEvents({
    click(e) {
      if (active) onAdd(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}

// Imperative edit layer: edits ONE selected building at a time. Draws it as a
// Leaflet polygon with Geoman drag/resize plus a draggable rotation handle.
// Editing one shape avoids the churn of managing all buildings at once.
function BuildingEditLayer({
  selectedIndex, building, onChange,
}: {
  selectedIndex: number | null;
  building: DetectedFeature | null;
  onChange: (index: number, patch: Partial<DetectedFeature>) => void;
}) {
  const map = useMap();
  const layersRef = useRef<L.Layer[]>([]);

  useEffect(() => {
    layersRef.current.forEach((l) => map.removeLayer(l));
    layersRef.current = [];
    if (selectedIndex === null || !building || !building.polygon) return;

    const i = selectedIndex;
    const b = building;
    const poly = L.polygon(b.polygon as [number, number][], {
      color: '#f59e0b', weight: 3, fillColor: '#f59e0b', fillOpacity: 0.35,
    }).addTo(map);
    layersRef.current.push(poly);

    // Show vertex + edge markers for resizing, and allow dragging the whole
    // shape. Passing draggable here keeps vertex-edit markers visible (calling
    // enableLayerDrag separately would hide them and only allow moving).
    (poly as any).pm.enable({
      allowSelfIntersection: false,
      draggable: true,
      snappable: false,
    });

    const commitShape = () => {
      const latlngs = (poly.getLatLngs()[0] as L.LatLng[]).map(
        (p) => [p.lat, p.lng] as [number, number]);
      if (latlngs.length >= 3) {
        // Preserve the exact vertices so non-rectangular shapes
        // (parallelograms, trapezoids, etc.) are kept as-drawn. Close the ring
        // and store the centroid as the building's lat/lng anchor.
        const ring = latlngs.slice();
        const first = ring[0], last = ring[ring.length - 1];
        if (first[0] !== last[0] || first[1] !== last[1]) ring.push(first);
        const cLat = latlngs.reduce((s, p) => s + p[0], 0) / latlngs.length;
        const cLng = latlngs.reduce((s, p) => s + p[1], 0) / latlngs.length;
        onChange(i, { lat: cLat, lng: cLng, polygon: ring });
      }
      positionHandle();
    };
    poly.on('pm:markerdragend', commitShape);
    poly.on('pm:edit', commitShape);
    poly.on('pm:dragend', commitShape);

    // Draggable rotation handle placed just outside the polygon's north edge.
    const mLat = METERS_PER_DEG_LAT;
    const handle = L.marker([b.lat, b.lng], {
      draggable: true,
      zIndexOffset: 1000,
      icon: L.divIcon({
        className: 'rotate-handle',
        html: '<div style="width:18px;height:18px;border-radius:50%;background:#7c3aed;border:2px solid white;box-shadow:0 0 4px rgba(0,0,0,0.6);cursor:grab"></div>',
        iconSize: [18, 18], iconAnchor: [9, 9],
      }),
    }).addTo(map);
    layersRef.current.push(handle);

    // Keep the handle above the current polygon center as the shape changes.
    function positionHandle() {
      const c = poly.getBounds().getCenter();
      const halfLen = poly.getBounds().getNorth() - c.lat;
      handle.setLatLng([c.lat + halfLen + 12 / mLat, c.lng]);
    }
    positionHandle();

    handle.on('drag', () => {
      const c = poly.getBounds().getCenter();
      const hp = handle.getLatLng();
      const dLat = (hp.lat - c.lat);
      const dLng = (hp.lng - c.lng);
      // Target angle of the handle from center (0 = north, clockwise).
      const target = Math.atan2(dLng, dLat);
      const prev = (handle as any)._prevAngle ?? target;
      const delta = target - prev;
      (handle as any)._prevAngle = target;
      if (!delta) return;
      // Rotate every polygon vertex about the center by delta (live).
      const cosD = Math.cos(delta), sinD = Math.sin(delta);
      const mLatL = METERS_PER_DEG_LAT;
      const mLngL = METERS_PER_DEG_LAT * Math.cos((c.lat * Math.PI) / 180);
      const ring = (poly.getLatLngs()[0] as L.LatLng[]).map((p) => {
        const x = (p.lng - c.lng) * mLngL;
        const y = (p.lat - c.lat) * mLatL;
        const rx = x * cosD - y * sinD;
        const ry = x * sinD + y * cosD;
        return L.latLng(c.lat + ry / mLatL, c.lng + rx / mLngL);
      });
      poly.setLatLngs(ring);
    });
    handle.on('dragstart', () => { (handle as any)._prevAngle = undefined; });
    handle.on('dragend', () => {
      commitShape();
    });

    return () => {
      layersRef.current.forEach((l) => map.removeLayer(l));
      layersRef.current = [];
    };
    // Only rebuild when the selection changes, not on every geometry edit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedIndex, map]);

  return null;
}

// Editable form shown in a building's popup: name, floors (=> height), width,
// length, and rotation. Commits changes to the parent, which recomputes the
// footprint polygon and persists.
function TreeEditor({
  tree, index, species, onApply, onDelete,
}: {
  tree: DetectedFeature;
  index: number;
  species?: { name: string; scientific: string; family: string; potency: number };
  onApply: (index: number, patch: { radius_m?: number; species_key?: string }) => void;
  onDelete: (index: number) => void;
}) {
  const [radius, setRadius] = useState(Math.round((tree.radius_m ?? 4) * 10) / 10);
  const [speciesKey, setSpeciesKey] = useState(tree.species_key ?? 'coast_live_oak');
  const info = SPECIES_INFO[speciesKey] ?? species;

  return (
    <div className="text-xs min-w-[190px] text-slate-900">
      <strong className="text-sm">{info?.name || 'Tree'}</strong><br />
      <em className="text-slate-500">{info?.scientific}</em>
      <div className="mt-1 space-y-0.5">
        <div>Family: <span className="font-medium">{info?.family}</span></div>
        <div>Allergen potency: <span className="font-medium">{info?.potency}/5</span></div>
      </div>
      <div className="mt-2">
        <label className="block text-slate-700 mb-0.5">Species</label>
        <select
          value={speciesKey}
          onChange={(e) => {
            const key = e.target.value;
            setSpeciesKey(key);
            onApply(index, { species_key: key });
          }}
          className="w-full border border-slate-300 rounded px-1.5 py-1 bg-white"
        >
          {SPECIES_OPTIONS.map((key) => (
            <option key={key} value={key}>{SPECIES_INFO[key]?.name ?? key}</option>
          ))}
        </select>
      </div>
      <div className="mt-2">
        <div className="flex items-center justify-between mb-0.5">
          <label className="text-slate-700">Canopy radius</label>
          <div className="flex items-center gap-1">
            <input
              type="number" min={0.5} max={30} step={0.5} value={radius}
              onChange={(e) => {
                const r = parseFloat(e.target.value);
                if (!Number.isNaN(r)) setRadius(r);
              }}
              onBlur={() => onApply(index, { radius_m: Math.min(30, Math.max(0.5, radius)) })}
              className="w-14 border border-slate-300 rounded px-1 py-0.5 text-right"
            />
            <span className="text-slate-500">m</span>
          </div>
        </div>
        <input
          type="range" min={0.5} max={30} step={0.5} value={radius}
          onChange={(e) => setRadius(parseFloat(e.target.value))}
          onMouseUp={() => onApply(index, { radius_m: radius })}
          onTouchEnd={() => onApply(index, { radius_m: radius })}
          className="w-full accent-emerald-600"
        />
      </div>
      <button
        onClick={() => onDelete(index)}
        className="mt-2 w-full px-2 py-1 bg-red-500 text-white font-semibold rounded hover:bg-red-600 transition"
      >
        Delete (not a tree)
      </button>
    </div>
  );
}

function BuildingEditor({
  building, index, onApply, onDelete,
}: {
  building: DetectedFeature;
  index: number;
  onApply: (index: number, patch: Partial<DetectedFeature>) => void;
  onDelete: (index: number) => void;
}) {
  const [name, setName] = useState(building.name ?? '');
  const [floors, setFloors] = useState(building.floors ?? 1);
  const [width, setWidth] = useState(Math.round(building.width_m ?? 24));
  const [length, setLength] = useState(Math.round(building.length_m ?? 18));
  const [angle, setAngle] = useState(Math.round(building.angle_deg ?? 0));

  const apply = (patch: Partial<DetectedFeature>) => onApply(index, patch);

  return (
    <div className="text-xs min-w-[200px] max-h-[45vh] overflow-y-auto pr-1 text-slate-900">
      <strong className="text-sm">Building</strong>
      <div className="mt-2 space-y-2">
        <div>
          <label className="block text-slate-700 mb-0.5">Name</label>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => apply({ name })}
            className="w-full border border-slate-300 rounded px-1.5 py-1"
            placeholder="e.g. Gym"
          />
        </div>
        <div className="flex items-center justify-between gap-2">
          <label className="text-slate-700">Floors</label>
          <div className="flex items-center gap-1">
            <button className="px-2 py-0.5 bg-slate-200 rounded font-bold"
              onClick={() => { const f = Math.max(1, floors - 1); setFloors(f); apply({ floors: f }); }}>-</button>
            <span className="w-8 text-center font-semibold">{floors}</span>
            <button className="px-2 py-0.5 bg-slate-200 rounded font-bold"
              onClick={() => { const f = floors + 1; setFloors(f); apply({ floors: f }); }}>+</button>
          </div>
        </div>
        <div className="text-slate-500 text-[10px] -mt-1">
          Height = {floors} x 3 m = <span className="font-semibold">{floors * 3} m</span>
        </div>
        <div>
          <label className="block text-slate-700 mb-0.5">Width: {width} m (E-W)</label>
          <input type="range" min={4} max={200} value={width}
            onChange={(e) => setWidth(parseInt(e.target.value))}
            onMouseUp={() => apply({ width_m: width })}
            onTouchEnd={() => apply({ width_m: width })}
            className="w-full accent-blue-600" />
        </div>
        <div>
          <label className="block text-slate-700 mb-0.5">Length: {length} m (N-S)</label>
          <input type="range" min={4} max={200} value={length}
            onChange={(e) => setLength(parseInt(e.target.value))}
            onMouseUp={() => apply({ length_m: length })}
            onTouchEnd={() => apply({ length_m: length })}
            className="w-full accent-blue-600" />
        </div>
        <div>
          <label className="block text-slate-700 mb-0.5">Rotation: {angle} deg</label>
          <input type="range" min={0} max={180} value={angle}
            onChange={(e) => setAngle(parseInt(e.target.value))}
            onMouseUp={() => apply({ angle_deg: angle })}
            onTouchEnd={() => apply({ angle_deg: angle })}
            className="w-full accent-blue-600" />
        </div>
        <button
          onClick={() => onDelete(index)}
          className="mt-1 w-full px-2 py-1 bg-red-500 text-white font-semibold rounded hover:bg-red-600 transition"
        >
          Delete (not a building)
        </button>
      </div>
    </div>
  );
}

export default function CampusMap({ heatmap, flora, buildings, campus, onTreeSelect, testEnabled, testParams, onTestToggle, onTestChange }: CampusMapProps) {
  const [showHeatmap, setShowHeatmap] = useState(true);
  const [showWindFlow, setShowWindFlow] = useState(false);
  const [windField, setWindField] = useState<WindFieldResponse | null>(null);
  const [windLoading, setWindLoading] = useState(false);
  const [showDetected, setShowDetected] = useState(true);
  const [showBuildings, setShowBuildings] = useState(true);
  const [addingBuilding, setAddingBuilding] = useState(false);
  const [editingShape, setEditingShape] = useState(false);
  const [selectedBuildingIndex, setSelectedBuildingIndex] = useState<number | null>(null);
  const [showEditHint, setShowEditHint] = useState(false);
  const [detectedTrees, setDetectedTrees] = useState<DetectedFeature[]>([]);
  const [detectedBuildings, setDetectedBuildings] = useState<DetectedFeature[]>([]);
  const [detecting, setDetecting] = useState(true);
  const [movingTrees, setMovingTrees] = useState(false);
  const [legendOpen, setLegendOpen] = useState(true);
  const [heatmapInfoOpen, setHeatmapInfoOpen] = useState(true);

  const campusKey = campus?.key || 'gunn';

  // Map bounds from the selected campus (fall back to Gunn's bounds). Memoized
  // so the reference stays stable across re-renders; otherwise a new array each
  // render would re-trigger the fit-to-bounds effect and snap the map view
  // (e.g. mid drag-edit), hiding the shape being edited.
  const bounds = useMemo<[[number, number], [number, number]]>(
    () => campus
      ? [[campus.bounds.south, campus.bounds.west], [campus.bounds.north, campus.bounds.east]]
      : SATELLITE_BOUNDS,
    [campus],
  );
  // Center on the image bounds (NOT the campus center, which can be offset and
  // would leave a black strip on one side).
  const center = useMemo<[number, number]>(
    () => [
      (bounds[0][0] + bounds[1][0]) / 2,
      (bounds[0][1] + bounds[1][1]) / 2,
    ],
    [bounds],
  );

  const deleteTree = (index: number) => {
    const updated = detectedTrees.filter((_, i) => i !== index);
    setDetectedTrees(updated);
    // Save to backend
    fetch(`${API_BASE}/detect/update?campus=${campusKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trees: updated }),
    }).catch(() => {});
  };

  // Edit a tree's canopy radius and/or species; regenerate its circular
  // footprint (when radius changes) and persist.
  const updateTree = (index: number, patch: { radius_m?: number; species_key?: string }) => {
    const updated = detectedTrees.map((t, i) => {
      if (i !== index) return t;
      const next = { ...t };
      if (patch.species_key !== undefined) next.species_key = patch.species_key;
      if (patch.radius_m !== undefined) {
        next.radius_m = patch.radius_m;
        next.polygon = circlePolygon(t.lat, t.lng, patch.radius_m);
      }
      return next;
    });
    setDetectedTrees(updated);
    fetch(`${API_BASE}/detect/update?campus=${campusKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trees: updated }),
    }).catch(() => {});
  };

  // Move a tree to a new location (lat/lng); regenerate its circular footprint
  // and persist. Called once when a drag finishes.
  const updateTreePosition = (index: number, lat: number, lng: number) => {
    const updated = detectedTrees.map((t, i) => {
      if (i !== index) return t;
      const r = t.radius_m ?? 4;
      return { ...t, lat, lng, polygon: circlePolygon(lat, lng, r) };
    });
    setDetectedTrees(updated);
    fetch(`${API_BASE}/detect/update?campus=${campusKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trees: updated }),
    }).catch(() => {});
  };

  const deleteBuilding = (index: number) => {
    const updated = detectedBuildings.filter((_, i) => i !== index);
    setDetectedBuildings(updated);
    // Persist the corrected building set to the cache the server serves.
    fetch(`${API_BASE}/detect/update?campus=${campusKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ buildings: updated }),
    }).catch(() => {});
  };

  const persistBuildings = (updated: DetectedFeature[]) => {
    fetch(`${API_BASE}/detect/update?campus=${campusKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ buildings: updated }),
    }).catch(() => {});
  };

  // Add a manually-placed building (default ~24 x 18 m footprint) at a point.
  const addBuilding = (lat: number, lng: number) => {
    const width_m = 24;
    const length_m = 18;
    const newBuilding: DetectedFeature = {
      lat, lng, type: 'building',
      width_m, length_m, angle_deg: 0,
      name: 'New building', floors: 1,
      polygon: rotatedRect(lat, lng, width_m, length_m, 0),
    };
    const updated = [...detectedBuildings, newBuilding];
    setDetectedBuildings(updated);
    persistBuildings(updated);
  };

  // Edit an existing building's name/floors/width/length/rotation; recompute
  // its footprint polygon and persist.
  const updateBuilding = (index: number, patch: Partial<DetectedFeature>) => {
    const updated = detectedBuildings.map((b, i) => {
      if (i !== index) return b;
      const merged = { ...b, ...patch };
      // If the caller supplied an explicit polygon (a freeform vertex/shape
      // edit), keep those exact vertices so parallelograms/trapezoids survive.
      // Otherwise (width/length/rotation sliders) regenerate a rectangle.
      if (patch.polygon === undefined) {
        const w = merged.width_m ?? 24;
        const l = merged.length_m ?? 18;
        const ang = merged.angle_deg ?? 0;
        merged.polygon = rotatedRect(merged.lat, merged.lng, w, l, ang);
      }
      return merged;
    });
    setDetectedBuildings(updated);
    persistBuildings(updated);
  };

  // Show the edit-shape hint briefly (then hide) when entering edit mode or
  // changing the selected building, so it does not permanently block the map.
  useEffect(() => {
    if (!editingShape) { setShowEditHint(false); return; }
    setShowEditHint(true);
    const t = setTimeout(() => setShowEditHint(false), 4000);
    return () => clearTimeout(t);
  }, [editingShape, selectedBuildingIndex]);

  useEffect(() => {
    setDetecting(true);
    fetch(`${API_BASE}/detect?campus=${campusKey}`)
      .then((r) => r.json())
      .then((data) => {
        setDetectedTrees(data.trees || []);
        setDetectedBuildings(data.buildings || []);
        setDetecting(false);
      })
      .catch(() => setDetecting(false));
  }, [campusKey]);

  useEffect(() => {
    if (!showWindFlow) return;
    let cancelled = false;
    setWindLoading(true);
    fetchWindField(campusKey, testEnabled ? testParams : undefined)
      .then((data) => {
        if (!cancelled) setWindField(data);
      })
      .catch(() => {
        if (!cancelled) setWindField(null);
      })
      .finally(() => {
        if (!cancelled) setWindLoading(false);
      });
    return () => { cancelled = true; };
  }, [showWindFlow, campusKey, testEnabled, JSON.stringify(testParams)]);

  return (
    <div className="w-full h-full flex flex-col" style={{ minHeight: '500px' }}>
      {/* Toolbar (outside the map) */}
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 bg-white border-b border-slate-200">
        <button
          onClick={() => setShowHeatmap(!showHeatmap)}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            showHeatmap ? 'bg-red-500 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {showHeatmap ? 'Hide Heatmap' : 'Show Heatmap'}
        </button>
        <button
          onClick={() => setShowWindFlow((on) => !on)}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            showWindFlow ? 'bg-sky-600 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {windLoading ? 'Loading wind…' : showWindFlow ? 'Hide Wind Flow' : 'Show Wind Flow'}
        </button>
        <button
          onClick={() => setShowDetected(!showDetected)}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            showDetected ? 'bg-emerald-500 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {showDetected ? 'Hide Trees' : 'Show Trees'}
        </button>
        <button
          onClick={() => setShowBuildings(!showBuildings)}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            showBuildings ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {showBuildings ? 'Hide Buildings' : 'Show Buildings'}
        </button>
        <div className="w-px h-5 bg-slate-200 mx-1" />
        <button
          onClick={() => { setAddingBuilding(!addingBuilding); setShowBuildings(true); }}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            addingBuilding ? 'bg-amber-500 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {addingBuilding ? 'Click map to add (done)' : 'Add Building'}
        </button>
        <button
          onClick={() => { setEditingShape(!editingShape); setShowBuildings(true); setSelectedBuildingIndex(null); }}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            editingShape ? 'bg-purple-600 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {editingShape ? 'Editing shapes (done)' : 'Edit Shape'}
        </button>
        <button
          onClick={() => { setMovingTrees(!movingTrees); setShowDetected(true); }}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            movingTrees ? 'bg-emerald-600 text-white' : 'bg-slate-100 text-slate-700 border border-slate-200'
          }`}
        >
          {movingTrees ? 'Moving trees (done)' : 'Move Trees'}
        </button>
        <div className="w-px h-5 bg-slate-200 mx-1" />
        <TestModePanel
          enabled={testEnabled}
          params={testParams}
          onToggle={onTestToggle}
          onChange={onTestChange}
        />
      </div>

      <div className="flex-1 relative">
      <MapContainer
        center={center}
        zoom={16}
        maxBounds={bounds}
        maxBoundsViscosity={1.0}
        style={{ width: '100%', height: '100%', background: '#0f172a' }}
        zoomControl={false}
        scrollWheelZoom={true}
        zoomSnap={0}
        zoomDelta={0.5}
        wheelPxPerZoomLevel={120}
        crs={L.CRS.EPSG3857}
      >
        {/* Clamp minimum zoom so the satellite image always fills the view */}
        <FitImageBounds bounds={bounds} />

        {/* Click-to-add-building when in add mode */}
        <AddBuildingHandler active={addingBuilding} onAdd={addBuilding} />

        {/* Use downloaded satellite image as background instead of tile API */}
        <ImageOverlay
          url={`${API_BASE}/static/satellite.jpg?campus=${campusKey}`}
          bounds={bounds}
        />

        <ZoomControl position="bottomright" />

        {/* Heatmap overlay */}
        <HeatmapOverlay heatmap={heatmap} visible={showHeatmap} bounds={bounds} buildings={detectedBuildings} />
        <WindFlowOverlay field={windField} visible={showWindFlow && !windLoading} buildings={detectedBuildings} />

        {/* Detected building rooftops (SAM segmentation) */}
        {showBuildings && detectedBuildings.map((b, i) => (
          (editingShape && selectedBuildingIndex === i) ? null : (
          <Polygon
            key={`bldg-${i}`}
            positions={b.polygon as [number, number][]}
            pathOptions={{ color: '#1e3a8a', weight: 1.5, fillColor: '#3b82f6', fillOpacity: 0.35 }}
            eventHandlers={{
              click: () => { if (editingShape) setSelectedBuildingIndex(i); },
            }}
          >
            {!editingShape && (
            <Popup minWidth={220} maxWidth={260} autoPan={true} keepInView={false} autoPanPadding={[40, 40]}>
              <BuildingEditor
                building={b}
                index={i}
                onApply={updateBuilding}
                onDelete={deleteBuilding}
              />
            </Popup>
            )}
          </Polygon>
          )
        ))}

        {/* Interactive shape editing for the selected building */}
        {editingShape && (
          <BuildingEditLayer
            selectedIndex={selectedBuildingIndex}
            building={selectedBuildingIndex !== null ? detectedBuildings[selectedBuildingIndex] : null}
            onChange={updateBuilding}
          />
        )}

        {/* Detected trees from satellite image recognition */}
        {showDetected && detectedTrees.map((tree, i) => {
          const species = SPECIES_INFO[tree.species_key || 'coast_live_oak'];
          const speciesColors: Record<string, string> = {
            valley_oak: '#166534', coast_live_oak: '#166534', redwood: '#dc2626',
            eucalyptus: '#6b7280', pine: '#f97316', chinese_elm: '#eab308',
            sycamore: '#06b6d4', perennial_grass: '#84cc16', palm: '#ec4899',
            cedar: '#7c3aed', olive: '#a3a300', other: '#86efac',
          };
          const color = speciesColors[tree.species_key || ''] || '#86efac';
          return (
            <Polygon
              key={`tree-${i}`}
              positions={tree.polygon as [number, number][]}
              pathOptions={{
                color,
                weight: 2,
                fillColor: color,
                fillOpacity: movingTrees ? 0.15 : 0.3,
                dashArray: movingTrees ? '4 3' : undefined,
              }}
            >
              {!movingTrees && (
              <Popup minWidth={200} maxWidth={240} autoPan={true} keepInView={false} autoPanPadding={[40, 40]}>
                <TreeEditor
                  tree={tree}
                  index={i}
                  species={species}
                  onApply={updateTree}
                  onDelete={deleteTree}
                />
              </Popup>
              )}
            </Polygon>
          );
        })}

        {/* Draggable handles for moving trees (only in Move Trees mode) */}
        {showDetected && movingTrees && detectedTrees.map((tree, i) => {
          const speciesColors: Record<string, string> = {
            valley_oak: '#166534', coast_live_oak: '#166534', redwood: '#dc2626',
            eucalyptus: '#6b7280', pine: '#f97316', chinese_elm: '#eab308',
            sycamore: '#06b6d4', perennial_grass: '#84cc16', palm: '#ec4899',
            cedar: '#7c3aed', olive: '#a3a300', other: '#86efac',
          };
          const color = speciesColors[tree.species_key || ''] || '#86efac';
          const icon = L.divIcon({
            className: 'tree-drag-handle',
            html: `<div style="width:14px;height:14px;border-radius:50%;background:${color};border:2px solid #fff;box-shadow:0 0 0 1px rgba(0,0,0,0.4);cursor:grab;"></div>`,
            iconSize: [14, 14],
            iconAnchor: [7, 7],
          });
          return (
            <Marker
              key={`tree-handle-${i}`}
              position={[tree.lat, tree.lng]}
              icon={icon}
              draggable={true}
              eventHandlers={{
                dragend: (e) => {
                  const ll = (e.target as L.Marker).getLatLng();
                  updateTreePosition(i, ll.lat, ll.lng);
                },
              }}
            >
              <Tooltip direction="top" offset={[0, -8]}>Drag to move this tree</Tooltip>
            </Marker>
          );
        })}
      </MapContainer>

      {/* Add-building mode hint */}
      {addingBuilding && (
        <div className="absolute top-4 left-1/2 -translate-x-1/2 z-[1000] bg-amber-500 text-white rounded-lg px-4 py-2 shadow-lg text-xs font-semibold">
          Click anywhere on the map to add a building. Click "Add Building" again to finish.
        </div>
      )}

      {/* Move-trees mode hint */}
      {movingTrees && (
        <div className="absolute top-4 left-1/2 -translate-x-1/2 z-[1000] bg-emerald-600 text-white rounded-lg px-4 py-2 shadow-lg text-xs font-semibold">
          Drag any circle's center dot to move that tree. Click "Move Trees" again to finish.
        </div>
      )}

      {/* Edit-shape mode hint (auto-hides after a few seconds) */}
      {editingShape && showEditHint && (
        <div className="absolute top-4 left-1/2 -translate-x-1/2 z-[1000] bg-purple-600 text-white rounded-lg px-4 py-2 shadow-lg text-xs font-semibold">
          {selectedBuildingIndex === null
            ? 'Click a building to select it, then drag its corners to resize or the purple dot to rotate.'
            : 'Drag corners to resize/reshape, drag the shape to move, or the purple dot to rotate. Click "Edit Shape" to finish.'}
        </div>
      )}

      {/* Status */}
      {detecting && (
        <div className="absolute top-4 left-4 z-[1000] bg-white/95 rounded-lg p-3 shadow-lg text-xs">
          <div className="flex items-center gap-2">
            <div className="animate-spin rounded-full h-3 w-3 border-b-2 border-emerald-600"></div>
            <span>Analyzing satellite imagery...</span>
          </div>
        </div>
      )}

      {/* Legend (collapsible so it doesn't block the map) */}
      {!detecting && showDetected && (
        legendOpen ? (
          <div className="absolute top-4 left-4 z-[1000] bg-white/95 backdrop-blur-sm rounded-lg p-3 shadow-lg text-xs">
            <div className="flex items-center justify-between gap-3 mb-2">
              <p className="font-semibold text-slate-700">Satellite Detection</p>
              <button
                onClick={() => setLegendOpen(false)}
                className="text-slate-400 hover:text-slate-700 leading-none text-sm font-bold"
                title="Minimize"
              >
                −
              </button>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-4 h-3 border-2 border-green-500 bg-green-200/60 inline-block rounded-full"></span>
              <span>Tree Canopy ({detectedTrees.length} detected)</span>
            </div>
          </div>
        ) : (
          <button
            onClick={() => setLegendOpen(true)}
            className="absolute top-4 left-4 z-[1000] bg-white/95 backdrop-blur-sm rounded-lg px-2.5 py-1.5 shadow-lg text-xs font-semibold text-slate-700 hover:bg-white flex items-center gap-1.5"
            title="Show detection legend"
          >
            <span className="w-3 h-2.5 border-2 border-green-500 bg-green-200/60 inline-block rounded-full"></span>
            Detection
          </button>
        )
      )}

      {showWindFlow && windField && !windLoading && (
        <div className="absolute bottom-4 right-16 z-[1000] bg-white/95 backdrop-blur-sm rounded-lg p-3 shadow-lg text-xs">
          <p className="font-semibold text-slate-700 mb-0.5">Wind speed</p>
          <p className="text-slate-400 mb-2">m/s · 2D NS arrows</p>
          <div className="flex gap-2">
            <div
              className="w-3.5 h-36 rounded-sm border border-slate-300"
              style={{ background: windSpeedGradientCss(windMaxSpeed(windField)) }}
            />
            <div className="h-36 flex flex-col justify-between text-slate-600 tabular-nums">
              {[1, 0.75, 0.5, 0.25, 0].map((t) => (
                <span key={t}>{(windMaxSpeed(windField) * t).toFixed(1)}</span>
              ))}
            </div>
          </div>
          <p className="text-slate-400 mt-2 leading-snug">
            Ambient {windField.wind?.speed?.toFixed(1)} m/s from {Math.round(windField.wind?.direction ?? 0)}°
          </p>
        </div>
      )}

      {/* Heatmap info (collapsible so it doesn't block the map) */}
      {showHeatmap && heatmap && (
        heatmapInfoOpen ? (
          <div className="absolute bottom-4 left-4 z-[1000] bg-white/95 backdrop-blur-sm rounded-lg p-3 shadow-lg text-xs">
            <div className="flex items-center justify-between gap-3 mb-1">
              <p className="font-semibold text-slate-700">Pollen Concentration (Today)</p>
              <button
                onClick={() => setHeatmapInfoOpen(false)}
                className="text-slate-400 hover:text-slate-700 leading-none text-sm font-bold"
                title="Minimize"
              >
                −
              </button>
            </div>
            <div className="flex items-center gap-1">
              <span className="text-green-600">Low</span>
              <div className="w-20 h-2 rounded-full" style={{
                background: 'linear-gradient(to right, #22c55e, #facc15, #f97316, #dc2626)'
              }} />
              <span className="text-red-700">High</span>
            </div>
            <p className="text-slate-500 mt-1">
              Current: {heatmap.max_concentration.toFixed(1)} grains/m³
            </p>
            <p className="text-slate-500">
              vs. Spring peak: {((heatmap as any).pct_of_peak || 0)}%
            </p>
            <p className="text-slate-400 text-[10px] mt-0.5">
              {heatmap.grid_size || 120}×{heatmap.grid_size || 120} grid
              {heatmap.grid_resolution_m ? ` · ${heatmap.grid_resolution_m} m cells` : ''}
              {heatmap.flow_model ? ` · ${heatmap.flow_model}` : ''}
            </p>
            <p className="text-slate-400 text-[10px] mt-0.5">
              Scale fixed to 500 grains/m³ (spring max)
            </p>
          </div>
        ) : (
          <button
            onClick={() => setHeatmapInfoOpen(true)}
            className="absolute bottom-4 left-4 z-[1000] bg-white/95 backdrop-blur-sm rounded-lg px-2.5 py-1.5 shadow-lg text-xs font-semibold text-slate-700 hover:bg-white flex items-center gap-1.5"
            title="Show pollen concentration key"
          >
            <span className="w-8 h-2 rounded-full inline-block" style={{
              background: 'linear-gradient(to right, #22c55e, #facc15, #f97316, #dc2626)'
            }} />
            Pollen
          </button>
        )
      )}
      </div>
    </div>
  );
}
