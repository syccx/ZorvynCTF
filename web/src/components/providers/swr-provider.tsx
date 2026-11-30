"use client";

import * as React from "react";
import { SWRConfig } from "swr";

export function SwrProvider({ children }: { children: React.ReactNode }) {
  return (
    <SWRConfig
      value={{
        dedupingInterval: 3000,
        errorRetryCount: 2,
        revalidateOnFocus: false,
      }}
    >
      {children}
    </SWRConfig>
  );
}
