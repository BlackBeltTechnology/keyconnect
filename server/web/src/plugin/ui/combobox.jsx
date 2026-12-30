// shadcn/ui Combobox (registry base-nova/combobox) on Base UI: the list every dropdown opens, with a search field on top.
// Items: { value, label, hint?, disabled? }, or groups { value: <heading>, items }.
import { Combobox as Base } from "@base-ui/react/combobox";
import { Icon } from "./icon.jsx";

export { Base };
/** Finds an item by its label or its hint (an email). */
export const useMatch = () => { const { contains } = Base.useFilter(); return (item, query) => contains(item.hint ? `${item.label} ${item.hint}` : item.label, query); };
export const sameValue = (a, b) => a?.value === b?.value;

/** `ticks`: a check box in front of every row (several choices), else a check mark behind the chosen one. */
const row = (ticks) => (i) => (
  <Base.Item key={i.value} value={i} disabled={i.disabled} data-slot="combobox-item" className="tw:group/item tw:flex tw:cursor-pointer tw:items-center tw:justify-between tw:gap-3 tw:rounded-sm tw:px-2 tw:py-1.5 tw:text-md tw:outline-none tw:data-disabled:cursor-not-allowed tw:data-disabled:text-faint tw:data-highlighted:bg-raised tw:max-sm:min-h-11">
    {ticks && <span aria-hidden="true" className="tw:flex tw:size-4 tw:shrink-0 tw:items-center tw:justify-center tw:rounded-sm tw:border tw:border-solid tw:border-input tw:bg-surface tw:group-data-selected/item:border-primary tw:group-data-selected/item:bg-primary tw:text-primary-foreground"><Base.ItemIndicator className="tw:flex"><Icon name="check" className="tw:size-3" /></Base.ItemIndicator></span>}
    <span className="tw:min-w-0 tw:grow tw:wrap-anywhere">{i.label}{i.hint && <small className="tw:block tw:text-xs tw:text-muted-foreground">{i.hint}</small>}</span>
    {!ticks && <Base.ItemIndicator className="tw:flex tw:text-primary"><Icon name="check" /></Base.ItemIndicator>}
  </Base.Item>
);

/** `anchor` and `finalFocus`: only for a dropdown without a Base trigger (select-search.jsx). */
export const ComboboxContent = ({ label, ticks, ...props }) => (
  <Base.Portal>
    <Base.Positioner sideOffset={4} align="start" anchor={props.anchor} className="tw:z-(--z-toast) tw:outline-none">
      <Base.Popup data-slot="combobox-content" aria-label={label} finalFocus={props.finalFocus} className="tw:flex tw:max-h-[min(22rem,var(--available-height))] tw:w-max tw:max-w-[min(26rem,var(--available-width))] tw:min-w-[max(var(--anchor-width),13rem)] tw:flex-col tw:overflow-hidden tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:text-foreground tw:shadow-lg tw:transition-opacity tw:duration-100 tw:data-starting-style:opacity-0">
        <div className="tw:flex tw:shrink-0 tw:items-center tw:gap-2 tw:border-0 tw:border-b tw:border-solid tw:border-border tw:px-3 tw:text-muted-foreground">
          <Icon name="search" />
          <Base.Input data-slot="combobox-input" aria-label={`Search ${label}`} placeholder="Search" className="tw:h-9 tw:w-full tw:min-w-0 tw:border-0 tw:bg-transparent tw:p-0 tw:text-md tw:text-foreground tw:outline-none tw:placeholder:text-faint tw:max-sm:h-11" />
        </div>
        <Base.Empty className="tw:text-sm tw:text-muted-foreground tw:not-empty:p-3">Nothing found.</Base.Empty>
        <Base.List data-slot="combobox-list" className="tw:min-h-0 tw:overflow-y-auto tw:overscroll-contain tw:p-1 tw:data-empty:p-0">
          {(i) => (i.items ? <Base.Group key={i.value} items={i.items}><Base.GroupLabel className="tw:px-2 tw:py-1.5 tw:text-xs tw:text-muted-foreground">{i.value}</Base.GroupLabel><Base.Collection>{row(ticks)}</Base.Collection></Base.Group> : row(ticks)(i))}
        </Base.List>
      </Base.Popup>
    </Base.Positioner>
  </Base.Portal>
);
