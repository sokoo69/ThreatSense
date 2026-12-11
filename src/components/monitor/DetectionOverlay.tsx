import { fitBoxToViewport } from '../../monitor/layout';
import { Box, FaceDetection } from '../../monitor/types';
import { EMOTION_LABELS } from '../../monitor/vocabulary';

function faceLabel(face: FaceDetection, index: number) {
  const name = `Face ${index + 1}`;
  if (!face.emotion) return name;
  return `${name}: ${EMOTION_LABELS[face.emotion]} ${Math.round(face.confidence * 100)}%`;
}

function Frame({ box, label, tone }: { box: Box; label: string; tone: string }) {
  return (
    <div
      className={`absolute border transition-[left,top,width,height] duration-300 ${tone}`}
      style={{
        left: `${box.x * 100}%`,
        top: `${box.y * 100}%`,
        width: `${box.w * 100}%`,
        height: `${box.h * 100}%`,
      }}
    >
      <span className="absolute bottom-full left-[-1px] whitespace-nowrap bg-slate-950/80 px-1 py-px text-[11px] font-semibold">
        {label}
      </span>
    </div>
  );
}

/** Pass `videoAspect` when the boxes sit over a video letterboxed inside a 16:9 viewport. */
export function DetectionOverlay({
  faceBox,
  faces,
  lipBox,
  videoAspect,
}: {
  faceBox: Box | null;
  /** Every face in view; the first is the one being lip-read. */
  faces?: FaceDetection[];
  lipBox: Box | null;
  videoAspect?: number;
}) {
  const place = (box: Box) => (videoAspect ? fitBoxToViewport(box, videoAspect) : box);

  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      {faces && faces.length > 0
        ? faces.map((face, index) => (
            <Frame
              key={index}
              box={place(face.box)}
              label={index === 0 ? `${faceLabel(face, 0)} · lip-read` : faceLabel(face, index)}
              tone={index === 0 ? 'border-cyan-400 text-cyan-300' : 'border-slate-300/70 text-slate-200'}
            />
          ))
        : faceBox && (
            <Frame box={place(faceBox)} label="Face: 96x96" tone="border-cyan-400 text-cyan-300" />
          )}
      {lipBox && (
        <Frame box={place(lipBox)} label="Lip ROI: 50x100" tone="border-yellow-400 text-yellow-300" />
      )}
    </div>
  );
}
