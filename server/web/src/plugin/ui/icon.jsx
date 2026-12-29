import { markLetters, markOf } from "../../lib/provider-mark.js";
import { cn } from "./cn.js";

/** An icon of the shared Tabler sprite. */
export const Icon = ({ name, className }) => (
  <svg data-slot="icon" className={cn("tw:size-4 tw:shrink-0", className)} aria-hidden="true"><use href={`${import.meta.env.BASE_URL}vendor/icons.svg#i-${name}`} /></svg>
);

/** A provider's one-colour logo, or its first two letters. */
export function ProviderMark({ id, name = id, icon }) {
  const mark = markOf(id, name);
  return (
    <span data-slot="provider-mark" aria-hidden="true" className="tw:grid tw:size-7 tw:shrink-0 tw:place-items-center tw:rounded-md tw:bg-raised tw:text-xs tw:font-semibold tw:text-foreground">
      {icon ? <Icon name={icon} /> : mark ? <svg className="tw:size-4.5 tw:fill-current"><use href={`/kc-plugin/vendor/providers.svg#p-${mark}`} /></svg> : markLetters(name)}
    </span>
  );
}
