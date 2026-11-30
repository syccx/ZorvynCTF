"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

interface ZorvynLogoProps {
  className?: string;
}

/**
 * Zorvyn Prism Z — 极简棱镜 Z 品牌标识
 * 两片 180° 中心对称的 45° 切割棱镜面，中间留出锐利负空间裂隙，
 * 在 16px~48px 及暗色/亮色模式下均保持高锐度辨识度。
 */
export function ZorvynLogo({ className }: ZorvynLogoProps) {
  const uid = React.useId().replace(/:/g, "");
  const upperGradId = `zorvyn-upper-${uid}`;
  const lowerGradId = `zorvyn-lower-${uid}`;

  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={cn("size-4 shrink-0", className)}
    >
      <defs>
        <linearGradient
          id={upperGradId}
          x1="6"
          y1="6"
          x2="26"
          y2="18"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#a78bfa" />
          <stop offset="55%" stopColor="#818cf8" />
          <stop offset="100%" stopColor="#38bdf8" />
        </linearGradient>
        <linearGradient
          id={lowerGradId}
          x1="6"
          y1="14"
          x2="26"
          y2="26"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#6366f1" />
          <stop offset="100%" stopColor="#a855f7" />
        </linearGradient>
      </defs>
      {/* Upper prism blade */}
      <path
        d="M6 6H26V10.2L18.7 17.5L15.8 14.6L20.2 10.2H6V6Z"
        fill={`url(#${upperGradId})`}
      />
      {/* Lower prism blade (180° rotational symmetry) */}
      <path
        d="M26 26H6V21.8L13.3 14.5L16.2 17.4L11.8 21.8H26V26Z"
        fill={`url(#${lowerGradId})`}
      />
    </svg>
  );
}
