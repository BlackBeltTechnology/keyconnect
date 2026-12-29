import { clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

const merge = extendTailwindMerge({ prefix: "tw", extend: { classGroups: { "font-size": [{ text: ["xs", "sm", "md", "lg"] }] } } });
/** Joins class names; a later Tailwind class wins over an earlier one of the same kind (shadcn/ui's `cn`). */
export const cn = (...parts) => merge(clsx(parts));
