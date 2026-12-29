import { useId } from "react";

/** An eight-pointed star. One letter for each cross-stitch: x and o are two colours, a dot is bare cloth. Draw another one here
 *  and the whole application wears it. Every row must be equally long. */
export const MOTIF = [
  "....x.....x.....",
  "....xx...xx.....",
  "o...xxx.xxx...o.",
  "...oxxx.xxxo....",
  "xxxx.xx.xx.xxxx.",
  ".xxxx.x.x.xxxx..",
  "..xxxx.o.xxxx...",
  "......ooo.......",
  "..xxxx.o.xxxx...",
  ".xxxx.x.x.xxxx..",
  "xxxx.xx.xx.xxxx.",
  "...oxxx.xxxo....",
  "o...xxx.xxx...o.",
  "....xx...xx.....",
  "....x.....x.....",
  "................",
];

/** The motif repeated over the whole box: a band when the box is one motif high. `size` is one stitch in pixels. */
export function Stitches({ size = 3, className = "" }: { size?: number; className?: string }) {
  const id = useId();
  const cross = (x: number, y: number) =>
    `M${x + 0.12} ${y + 0.12}l.76 .76M${x + 0.88} ${y + 0.12}l-.76 .76`;
  const path = (letter: string) =>
    MOTIF.flatMap((row, y) => [...row].map((cell, x) => (cell === letter ? cross(x, y) : ""))).join("");
  const width = MOTIF[0]!.length;
  const height = MOTIF.length;
  return (
    <svg aria-hidden className={className} width="100%" height="100%">
      <pattern id={id} width={width * size} height={height * size} patternUnits="userSpaceOnUse">
        <g transform={`scale(${size})`} strokeWidth="0.36" fill="none">
          <path d={path("x")} stroke="currentColor" />
          <path d={path("o")} stroke="var(--thread)" />
        </g>
      </pattern>
      <rect width="100%" height="100%" fill={`url(#${id})`} />
    </svg>
  );
}
