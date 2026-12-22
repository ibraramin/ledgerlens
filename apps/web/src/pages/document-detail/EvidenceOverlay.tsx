import { cn } from "../../components/ui";

export interface OverlayBox {
  /** Normalized [x0, y0, x1, y1] in 0..1. */
  bbox: [number, number, number, number];
  label: string;
}

export interface EvidenceOverlayProps {
  boxes: OverlayBox[];
}

/**
 * Evidence highlight layer drawn over the page (percent positioning tracks
 * the canvas/image container at every zoom level). Visual enhancement only —
 * the field row and viewer caption carry the same information as text
 * (RESEARCH.md §5). Never shown when there is nothing to highlight.
 */
export function EvidenceOverlay({ boxes }: EvidenceOverlayProps) {
  if (boxes.length === 0) return null;
  return (
    <div data-testid="bbox-overlay" className="pointer-events-none absolute inset-0 z-10">
      {boxes.map((box, index) => {
        const [x0, y0, x1, y1] = box.bbox;
        const placeLabelInside = y0 < 0.06;
        return (
          <div
            key={`${index}-${x0.toFixed(4)}-${y0.toFixed(4)}`}
            data-testid="bbox-box"
            className="absolute rounded-sm border-2 border-accent bg-accent/15 shadow-[0_0_0_1px_rgba(255,255,255,0.7)]"
            style={{
              left: `${x0 * 100}%`,
              top: `${y0 * 100}%`,
              width: `${(x1 - x0) * 100}%`,
              height: `${(y1 - y0) * 100}%`,
            }}
          >
            <span
              className={cn(
                "absolute left-0 whitespace-nowrap rounded bg-accent px-1.5 py-0.5 text-[0.6875rem] font-semibold leading-none text-accent-fg shadow-xs",
                placeLabelInside ? "top-0" : "-top-5",
              )}
            >
              {box.label}
            </span>
          </div>
        );
      })}
    </div>
  );
}
