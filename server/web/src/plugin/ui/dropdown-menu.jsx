// shadcn/ui Dropdown Menu (registry base-nova/dropdown-menu) on Base UI: the actions behind a row's "More" button.
// Items: { label, danger?, disabled?, onSelect }. A dangerous item sits last, under a line.
import { Menu as Base } from "@base-ui/react/menu";

export { Base };
export const DropdownMenuContent = ({ label, items, anchor }) => (
  <Base.Portal>
    <Base.Positioner sideOffset={4} align="end" anchor={anchor} className="tw:z-(--z-toast) tw:outline-none">
      <Base.Popup data-slot="dropdown-menu-content" aria-label={label} finalFocus={false} className="tw:min-w-40 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-1 tw:text-foreground tw:shadow-lg tw:outline-none tw:transition-opacity tw:duration-100 tw:data-starting-style:opacity-0">
        {items.map((i) => [
          i.danger && <Base.Separator key="line" className="tw:-mx-1 tw:my-1 tw:h-px tw:bg-border" />,
          <Base.Item key={i.label} disabled={i.disabled} onClick={i.onSelect} data-slot="dropdown-menu-item" data-danger={i.danger || undefined} className="tw:flex tw:cursor-pointer tw:items-center tw:rounded-sm tw:px-2 tw:py-1.5 tw:text-md tw:outline-none tw:data-danger:text-destructive tw:data-disabled:cursor-not-allowed tw:data-disabled:text-faint tw:data-highlighted:bg-raised tw:max-sm:min-h-11">{i.label}</Base.Item>,
        ])}
      </Base.Popup>
    </Base.Positioner>
  </Base.Portal>
);
