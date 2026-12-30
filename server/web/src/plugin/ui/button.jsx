import { cva } from "class-variance-authority";
import { cn } from "./cn.js";
import { Icon } from "./icon.jsx";

const button = cva("tw:inline-flex tw:shrink-0 tw:cursor-pointer tw:items-center tw:justify-center tw:gap-2 tw:rounded-md tw:border tw:font-medium tw:whitespace-nowrap tw:no-underline tw:transition-colors tw:focus-visible:outline-2 tw:focus-visible:outline-offset-2 tw:focus-visible:outline-ring tw:disabled:cursor-not-allowed tw:disabled:opacity-50 tw:max-sm:min-h-11", {
  variants: {
    variant: {
      default: "tw:border-primary tw:bg-primary tw:text-primary-foreground tw:hover:border-primary-hover tw:hover:bg-primary-hover",
      outline: "tw:border-input tw:bg-surface tw:text-foreground tw:hover:bg-raised",
      ghost: "tw:border-transparent tw:bg-transparent tw:text-muted-foreground tw:hover:bg-muted tw:hover:text-foreground",
      destructive: "tw:border-destructive tw:bg-transparent tw:text-destructive tw:hover:bg-destructive-soft",
      "ghost-danger": "tw:border-transparent tw:bg-transparent tw:text-destructive tw:hover:bg-destructive-soft",
    },
    size: {
      default: "tw:h-8.5 tw:px-3 tw:text-md",
      sm: "tw:h-7 tw:px-2 tw:text-sm",
      block: "tw:h-11 tw:w-full tw:px-3 tw:text-md",
      icon: "tw:size-7 tw:p-0 tw:max-sm:min-w-11",
    },
  },
  defaultVariants: { variant: "outline", size: "default" },
});

/** shadcn/ui Button. `href` renders a link that opens in a new tab. */
export function Button({ variant, size, icon, className, children, href, ...props }) {
  const shared = { "data-slot": "button", "data-variant": variant, className: cn(button({ variant, size }), className) };
  const inner = <>{icon && <Icon name={icon} />}{children}</>;
  return href ? <a {...shared} href={href} target="_blank" rel="noopener noreferrer" {...props}>{inner}</a> : <button type="button" {...shared} {...props}>{inner}</button>;
}
