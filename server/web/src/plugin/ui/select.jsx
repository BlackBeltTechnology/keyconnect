import { cn } from "./cn.js";
import { Base, ComboboxContent, sameValue, useMatch } from "./combobox.jsx";
import { Icon } from "./icon.jsx";

/** A dropdown with a search field (shadcn/ui Combobox). `options`: [[value, label], ...]; `label` names the search field. */
export function Select({ id, value, onChange, options, className, label = "the list" }) {
  const items = options.map(([v, text]) => ({ value: v, label: text }));
  return (
    <Base.Root items={items} value={items.find((i) => i.value === value) ?? null} onValueChange={(i) => i && onChange(i.value)} isItemEqualToValue={sameValue} filter={useMatch()} autoHighlight>
      <Base.Trigger id={id} aria-labelledby={`${id}-label`} data-slot="select" className={cn("tw:box-border tw:flex tw:h-8.5 tw:w-full tw:min-w-0 tw:cursor-pointer tw:items-center tw:justify-between tw:gap-2 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:px-3 tw:text-md tw:text-foreground tw:hover:bg-muted tw:focus-visible:outline-2 tw:focus-visible:outline-offset-1 tw:focus-visible:outline-ring tw:max-sm:min-h-11", className)}>
        <span className="tw:truncate"><Base.Value /></span>
        <Icon name="chevron-down" className="tw:text-muted-foreground" />
      </Base.Trigger>
      <ComboboxContent label={label} />
    </Base.Root>
  );
}
