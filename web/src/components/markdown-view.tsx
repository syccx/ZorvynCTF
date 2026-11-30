"use client";

import * as React from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";

export const REMARK_PLUGINS = [remarkGfm];

export const BASE_MD_COMPONENTS: Components = {
  h1: (props) => (
    <h1 className="mt-5 font-mono text-base font-bold text-foreground first:mt-0" {...props} />
  ),
  h2: (props) => (
    <h2
      className="mt-5 border-l-2 border-primary/60 pl-2.5 font-mono text-sm font-bold text-primary first:mt-0"
      {...props}
    />
  ),
  h3: (props) => (
    <h3 className="mt-4 font-mono text-[13px] font-semibold text-foreground" {...props} />
  ),
  p: (props) => (
    <p className="my-2 text-[13px] leading-relaxed text-foreground/85" {...props} />
  ),
  ul: (props) => (
    <ul className="my-2 list-disc space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />
  ),
  ol: (props) => (
    <ol className="my-2 list-decimal space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />
  ),
  strong: (props) => <strong className="font-semibold text-primary" {...props} />,
  a: (props) => (
    <a
      className="text-primary underline underline-offset-2"
      target="_blank"
      rel="noreferrer"
      {...props}
    />
  ),
  blockquote: (props) => (
    <blockquote
      className="my-2 border-l-2 border-border bg-muted/30 px-3 py-2 text-xs italic text-muted-foreground"
      {...props}
    />
  ),
  pre: (props) => (
    <pre
      className="my-2 overflow-auto rounded-lg border border-border/60 bg-background/70 p-3 font-mono text-xs leading-relaxed [&_code]:bg-transparent [&_code]:!text-foreground/90"
      {...props}
    />
  ),
  code: (props) => (
    <code
      className="rounded bg-muted/60 px-1 py-0.5 font-mono text-[12px] text-primary"
      {...props}
    />
  ),
  table: (props) => <table className="my-2 w-full border-collapse text-xs" {...props} />,
  th: (props) => (
    <th
      className="border border-border/60 bg-muted/50 px-2 py-1.5 text-left font-mono text-[12px] text-foreground"
      {...props}
    />
  ),
  td: (props) => (
    <td className="border border-border/60 px-2 py-1.5 align-top text-foreground/85" {...props} />
  ),
  hr: () => <hr className="my-3 border-border/60" />,
};

export const MarkdownView = React.memo(function MarkdownView({
  content,
  components,
}: {
  content: string;
  components?: Components;
}) {
  return (
    <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={components ?? BASE_MD_COMPONENTS}>
      {content}
    </ReactMarkdown>
  );
});
