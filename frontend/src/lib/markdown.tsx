import React from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import { cn, safeHref } from './utils';

/**
 * Threat Model T7 — sanitized Markdown pipeline.
 *
 * - Raw HTML is never enabled in the pipeline (no raw-HTML rehype plugin is
 *   installed) and the sanitize schema runs after parsing, so script, frame,
 *   object, embed and inline-SVG elements, `on*` handlers and `style`
 *   attributes are stripped even if they appear in GFM.
 * - `urlTransform` is the last line of defence for link/image targets:
 *   only http(s), mailto and relative URLs survive.
 */
const ALLOWED_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

export function safeUrlTransform(url: string): string {
  const value = (url || '').trim();
  if (!value) return '';
  if (value.startsWith('/') || value.startsWith('#')) return value;
  try {
    const parsed = new URL(value);
    return ALLOWED_PROTOCOLS.has(parsed.protocol) ? parsed.toString() : '';
  } catch {
    return '';
  }
}

const schema = {
  ...defaultSchema,
  tagNames: (defaultSchema.tagNames || []).filter(
    (tag) => !['iframe', 'object', 'embed', 'form', 'input', 'button', 'style', 'script'].includes(tag)
  ),
  attributes: {
    ...defaultSchema.attributes,
    a: [...(defaultSchema.attributes?.a || []), 'target', 'rel'],
    code: [...(defaultSchema.attributes?.code || []), 'className'],
    span: [...(defaultSchema.attributes?.span || []), 'className'],
  },
  protocols: {
    ...defaultSchema.protocols,
    href: ['http', 'https', 'mailto'],
    src: ['http', 'https'],
  },
};

const components: Components = {
  a: ({ href, children, ...rest }) => {
    const safe = safeHref(href);
    if (!safe) return <span className="text-fg-muted">{children}</span>;
    const external = /^https?:/i.test(safe);
    return (
      <a
        {...rest}
        href={safe}
        {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
      >
        {children}
      </a>
    );
  },
  img: ({ src, alt }) => {
    const safe = safeHref(typeof src === 'string' ? src : undefined);
    if (!safe || !/^https:/i.test(safe)) return null;
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={safe} alt={alt || ''} loading="lazy" className="max-h-72 rounded-lg border border-border" />;
  },
};

export interface SafeMarkdownProps {
  children?: string | null;
  className?: string;
  compact?: boolean;
}

export const SafeMarkdown: React.FC<SafeMarkdownProps> = ({ children, className, compact }) => {
  const value = (children || '').trim();
  if (!value) {
    return <span className={cn('text-[11.5px] italic text-fg-subtle', className)}>No content</span>;
  }
  return (
    <div className={cn('markdown', compact && 'compact', className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeSanitize, schema]]}
        urlTransform={safeUrlTransform}
        components={components}
      >
        {value}
      </ReactMarkdown>
    </div>
  );
};

export default SafeMarkdown;
