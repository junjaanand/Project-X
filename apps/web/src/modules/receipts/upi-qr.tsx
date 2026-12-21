"use client";

import { useMemo } from "react";
import QRCode from "qrcode";

export function buildQrGrid(payload: string): { size: number; cells: boolean[] } {
  const qr = QRCode.create(payload, { errorCorrectionLevel: "M" });
  const size = qr.modules.size;
  const cells = Array.from(qr.modules.data, (v) => Boolean(v));
  return { size, cells };
}

export function UpiQrCode({
  uri,
  sizePx = 128,
}: {
  uri: string;
  sizePx?: number;
}) {
  const grid = useMemo(() => buildQrGrid(uri), [uri]);
  const margin = 2;
  const viewSize = grid.size + margin * 2;

  return (
    <svg
      width={sizePx}
      height={sizePx}
      viewBox={`0 0 ${viewSize} ${viewSize}`}
      shapeRendering="crispEdges"
      role="img"
      aria-label="UPI Payment QR Code"
      className="mx-auto bg-white"
    >
      <rect width={viewSize} height={viewSize} fill="#ffffff" />
      {grid.cells.map((filled, idx) => {
        if (!filled) return null;
        const xOffset = idx % grid.size;
        const x = xOffset + margin;
        const y = (idx - xOffset) / grid.size + margin;
        return <rect key={idx} x={x} y={y} width={1} height={1} fill="#000000" />;
      })}
    </svg>
  );
}
