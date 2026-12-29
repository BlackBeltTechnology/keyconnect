import { Select as Base } from "@base-ui/react/select";
import { cn } from "./cn.js";
import { Icon } from "./icon.jsx";

/** shadcn/ui Select on Base UI. `options`: [[value, label], ...]. */
export function Select({ id, value, onChange, options, className }) {
  const items = options.map(([v, label]) => ({ value: v, label }));
  return (
    <Base.Root items={items} value={value} onValueChange={onChange}>
      <Base.Trigger id={id} aria-labelledby={`${id}-label`} data-slot="select" className={cn("tw:box-border tw:flex tw:h-8.5 tw:w-full tw:min-w-0 tw:cursor-pointer tw:items-center tw:justify-between tw:gap-2 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:px-3 tw:text-md tw:text-foreground tw:hover:bg-muted tw:focus-visible:outline-2 tw:focus-visible:outline-offset-1 tw:focus-visible:outline-ring tw:max-sm:min-h-11", className)}>
        <Base.Value className="tw:truncate" />
        <Base.Icon className="tw:flex tw:text-muted-foreground"><Icon name="chevron-down" /></Base.Icon>
      </Base.Trigger>
      <Base.Portal>
        <Base.Positioner sideOffset={4} alignItemWithTrigger={false} className="tw:z-(--z-toast) tw:outline-none">
          <Base.Popup className="tw:max-h-(--available-height) tw:min-w-(--anchor-width) tw:overflow-y-auto tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-1 tw:text-foreground tw:shadow-lg tw:transition-opacity tw:duration-100 tw:data-starting-style:opacity-0">
            <Base.List>
              {items.map((i) => (
                <Base.Item key={i.value} value={i.value} className="tw:flex tw:cursor-pointer tw:items-center tw:justify-between tw:gap-3 tw:rounded-sm tw:px-2 tw:py-1.5 tw:text-md tw:outline-none tw:data-highlighted:bg-raised tw:max-sm:min-h-11">
                  <Base.ItemText>{i.label}</Base.ItemText>
                  <Base.ItemIndicator className="tw:flex tw:text-primary"><Icon name="check" /></Base.ItemIndicator>
                </Base.Item>
              ))}
            </Base.List>
          </Base.Popup>
        </Base.Positioner>
      </Base.Portal>
    </Base.Root>
  );
}
