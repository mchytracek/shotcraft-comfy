// SPDX-License-Identifier: MIT
import React from 'react';
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { LoopingClip } from './ClipCard';

// MaterialPlate — generated image or clip (comfyui/shotgen.py) as the full-bleed
// ground of a shot. UI screenshots, type and logos go into `children`: they stay
// razor-sharp DOM on top and are never part of the generated picture.
//
//   <MaterialPlate {...MATERIAL.studio} durationInFrames={SHOTS.open.dur} grade="#1f3d2f">
//     <Headline />
//   </MaterialPlate>
//
// `scrim` darkens (or lightens) the side where type sits; `grade` pulls the picture
// towards a brand colour so plate and UI read as one film.

const SCRIM = { left: '90deg', right: '270deg', top: '180deg', bottom: '0deg' } as const;

export const MaterialPlate: React.FC<{
  src: string; // path under public/, e.g. MATERIAL.studio.src
  kind?: 'plate' | 'figure' | 'clip' | 'music'; // from MATERIAL
  frames?: number; // clip length in frames (from MATERIAL) — longer shots crossfade-loop
  durationInFrames?: number; // shot duration; drives push and loop
  push?: number; // total scale gain over the shot; 0 = locked. Clips default to 0
  focus?: [number, number]; // push origin in %, default centre
  scrim?: { side: keyof typeof SCRIM; color?: string; strength?: number };
  grade?: string;
  gradeStrength?: number;
  children?: React.ReactNode;
}> = ({
  src,
  kind = 'plate',
  frames,
  durationInFrames,
  push,
  focus = [50, 50],
  scrim,
  grade,
  gradeStrength = 0.25,
  children,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames: compDuration } = useVideoConfig();
  const dur = durationInFrames ?? compDuration;
  const isClip = kind === 'clip';
  const gain = push ?? (isClip ? 0 : 0.05);
  const scale = interpolate(frame, [0, Math.max(1, dur - 1)], [1, 1 + gain], {
    easing: Easing.inOut(Easing.sin),
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const c = scrim?.color ?? '#000000';
  const pct = Math.round((scrim?.strength ?? 0.6) * 100);

  return (
    <AbsoluteFill style={{ overflow: 'hidden', backgroundColor: '#000' }}>
      <AbsoluteFill style={{ transform: `scale(${scale})`, transformOrigin: `${focus[0]}% ${focus[1]}%` }}>
        {isClip ? (
          <LoopingClip
            src={src}
            width="100%"
            height="100%"
            loopDurationInFrames={frames && frames < dur ? frames : undefined}
            loopCrossfadeInFrames={15}
            durationInFrames={dur}
          />
        ) : (
          <Img src={staticFile(src)} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
        )}
      </AbsoluteFill>
      {grade ? (
        <AbsoluteFill style={{ backgroundColor: grade, mixBlendMode: 'soft-light', opacity: gradeStrength * 2 }} />
      ) : null}
      {scrim ? (
        <AbsoluteFill
          style={{
            background: `linear-gradient(${SCRIM[scrim.side]}, color-mix(in srgb, ${c} ${pct}%, transparent) 0%, color-mix(in srgb, ${c} ${Math.round(pct * 0.6)}%, transparent) 35%, transparent 75%)`,
          }}
        />
      ) : null}
      {children}
    </AbsoluteFill>
  );
};
