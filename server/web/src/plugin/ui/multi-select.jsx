// shadcn/ui Combobox with several choices (a filter): a tick per row, the list stays open while ticking, the button says what
// is chosen.
import { Base, ComboboxContent, sameValue, useMatch } from "./combobox.jsx";
import { Icon } from "./icon.jsx";

/** `options`: [{ value, label, hint? }]; `all`: the text when nothing is chosen ("All models"); `count(n)`: "3 models". */
export function MultiSelect({ value, onChange, options, all, label, icon = "filter", count }) {
  const chosen = value.map((v) => options.find((o) => o.value === v) || { value: v, label: count(1) });
  return (
    <Base.Root multiple items={options} value={chosen} onValueChange={(v) => onChange(v.map((o) => o.value))} isItemEqualToValue={sameValue} filter={useMatch()} autoHighlight>
      <Base.Trigger aria-label={`${label}: ${chosen.length ? chosen.map((o) => o.label).join(", ") : all}`} data-slot="multi-select" data-active={chosen.length > 0 || undefined} className="tw:box-border tw:flex tw:h-8.5 tw:w-48 tw:cursor-pointer tw:items-center tw:gap-2 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:px-3 tw:text-md tw:text-foreground tw:hover:bg-muted tw:data-active:border-primary tw:max-sm:h-11 tw:max-sm:w-full">
        <Icon name={icon} className="tw:text-muted-foreground" />
        <span className="tw:grow tw:truncate tw:text-start">{!chosen.length ? all : chosen.length === 1 ? chosen[0].label : count(chosen.length)}</span>
        <Icon name="chevron-down" className="tw:text-muted-foreground" />
      </Base.Trigger>
      <ComboboxContent label={label} ticks />
    </Base.Root>
  );
}
