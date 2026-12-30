// The table of every page: shadcn/ui Data Table on TanStack Table. A click on a heading sorts (up, down, off), the funnel
// next to it filters that column. On a phone, where headings are hidden, "Sort by" and "Filter" sit above the rows.
// columns: [{ id, header, value(row), cell(row) | html(row), filter?, right?, width? }]. No `value`: neither sort nor filter.
// filter: "text" (contains), "number" (from, to), "date" (since), "choice" (pick values; value may be a list) or false.
import { columnFilteringFeature, createFilteredRowModel, createSortedRowModel, filterFns, rowSortingFeature, sortFns, tableFeatures, useTable } from "@tanstack/react-table";
import { Popover } from "@base-ui/react/popover";
import { useLayoutEffect, useMemo, useRef } from "react";
import { applyStyles } from "../../lib/dom.js";
import { Button } from "./button.jsx";
import { cn } from "./cn.js";
import { Input } from "./field.jsx";
import { Icon } from "./icon.jsx";
import { Select } from "./select.jsx";

const features = tableFeatures({ rowSortingFeature, sortedRowModel: createSortedRowModel(), sortFns, columnFilteringFeature, filteredRowModel: createFilteredRowModel(), filterFns });

const SINCE = [[1 / 24, "Last hour"], [1, "Last 24 hours"], [7, "Last 7 days"], [30, "Last 30 days"]];
const UNIT = { k: 1e3, m: 1e6, b: 1e9 };
/** "10k", "$1.5" and "20%" as people type them; NaN when it is not a number. */
const amount = (text) => { const m = /^\$?\s*(\d*[.,]?\d+)\s*([kmb]?)\s*%?$/i.exec(text.trim()); return m ? Number(m[1].replace(",", ".")) * (UNIT[m[2].toLowerCase()] || 1) : NaN; };
const list = (v) => (Array.isArray(v) ? v : v == null || v === "" ? [] : [String(v)]);
const MATCH = {
  text: (v, f) => String(v ?? "").toLowerCase().includes(f.trim().toLowerCase()),
  number: (v, [from, to]) => { const a = amount(from), b = amount(to); return (Number.isNaN(a) || (v ?? 0) >= a) && (Number.isNaN(b) || (v ?? 0) <= b); },
  date: (v, days) => v != null && v >= Date.now() - days * 86_400_000,
  choice: (v, f) => list(v).some((x) => f.includes(x)),
};
const EMPTY = { text: (f) => !f.trim(), number: ([a, b]) => Number.isNaN(amount(a)) && Number.isNaN(amount(b)), date: (f) => !f, choice: (f) => !f.length };
const kindOf = (c) => (c.value ? c.filter ?? (c.right ? "number" : "text") : false);

function Filter({ column, rows, id }) {
  const c = column.columnDef.meta, kind = kindOf(c), value = column.getFilterValue();
  if (kind === "text") return <Input id={id} aria-label={`${c.header} contains`} placeholder="Contains" value={value ?? ""} onChange={(e) => column.setFilterValue(e.target.value || undefined)} />;
  if (kind === "number") {
    const now = value ?? ["", ""], set = (i, v) => { const n = [...now]; n[i] = v; column.setFilterValue(n[0] || n[1] ? n : undefined); };
    return <div className="tw:flex tw:items-center tw:gap-2">{["From", "To"].map((l, i) => <Input key={l} id={i ? undefined : id} inputMode="text" aria-label={`${c.header} ${l.toLowerCase()}`} placeholder={l} className="tw:w-24" value={now[i]} onChange={(e) => set(i, e.target.value)}
      aria-invalid={now[i] && Number.isNaN(amount(now[i])) ? true : undefined} />)}</div>;
  }
  const options = kind === "date" ? SINCE : [...new Set(rows.flatMap((r) => list(c.value(r))))].sort().map((v) => [v, v]);
  const on = (v) => (kind === "date" ? value === v : !!value?.includes(v));
  const pick = (v) => { if (kind === "date") return column.setFilterValue(on(v) ? undefined : v); const n = on(v) ? value.filter((x) => x !== v) : [...(value || []), v]; column.setFilterValue(n.length ? n : undefined); };
  return <div role="group" aria-label={c.header} className="tw:-mx-1 tw:flex tw:max-h-64 tw:flex-col tw:overflow-y-auto">{options.map(([v, label]) => (
    <label key={v} className="tw:flex tw:cursor-pointer tw:items-center tw:gap-2 tw:rounded-sm tw:px-1 tw:py-1.5 tw:text-md tw:hover:bg-raised tw:max-sm:min-h-11">
      <input type="checkbox" checked={on(v)} onChange={() => pick(v)} className="tw:m-0 tw:size-4 tw:accent-primary" />{label}</label>))}</div>;
}

const Popup = ({ label, children }) => (
  <Popover.Portal><Popover.Positioner sideOffset={4} align="start" collisionPadding={8} className="tw:z-(--z-toast) tw:outline-none">
    <Popover.Popup aria-label={label} data-slot="table-filter" className="tw:flex tw:max-h-[min(28rem,var(--available-height))] tw:w-max tw:max-w-[min(20rem,var(--available-width))] tw:min-w-56 tw:flex-col tw:gap-3 tw:overflow-y-auto tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:p-3 tw:text-foreground tw:shadow-lg tw:outline-none">{children}</Popover.Popup>
  </Popover.Positioner></Popover.Portal>);
const Clear = ({ onClick }) => <Button size="sm" variant="ghost" className="tw:self-start tw:-ml-2" onClick={onClick}>Clear</Button>;
const Title = ({ children }) => <span className="tw:text-sm tw:font-medium">{children}</span>;
const Arrow = ({ now }) => <Icon name="chevron-down" className={cn("tw:size-3.5 tw:transition-opacity", now === "asc" && "tw:rotate-180", !now && "tw:opacity-40 tw:group-hover:opacity-100")} />;
const HEAD = "tw:inline-flex tw:cursor-pointer tw:items-center tw:rounded-sm tw:border-0 tw:bg-transparent tw:text-inherit tw:hover:text-foreground tw:focus-visible:outline-2 tw:focus-visible:outline-ring";

/** `sort`: the first order, { id, desc }. `empty`: shown instead of the rows when there are none at all. */
export function DataTable({ caption, columns, rows, sort, rowKey, onRow, rowLink, empty, className }) {
  const wrap = useRef(null);
  const defs = useMemo(() => columns.map((c) => ({ id: c.id, accessorFn: (r) => { const v = c.value?.(r); return v ?? undefined; }, meta: c, sortUndefined: "last", enableSorting: !!c.value, sortDescFirst: !!c.right || c.filter === "date",
    sortFn: c.right || c.filter === "date" ? "basic" : "alphanumeric", enableColumnFilter: !!kindOf(c), filterFn: Object.assign((row, id, f) => MATCH[kindOf(c)](row.getValue(id), f), { autoRemove: (f) => f == null || EMPTY[kindOf(c)](f) }) })), [columns]);
  const table = useTable({ features, columns: defs, data: rows, getRowId: rowKey, initialState: { sorting: sort ? [sort] : [] } });
  useLayoutEffect(() => { if (wrap.current) applyStyles(wrap.current); }); // bars in `html` cells get their width through the CSSOM (CSP)
  const id = `t-${caption.toLowerCase().replace(/\W+/g, "-")}`, sorted = table.state.sorting[0], filters = table.state.columnFilters;
  const shown = table.getRowModel().rows, cols = table.getAllLeafColumns(), can = cols.filter((c) => c.getCanFilter()), sortable = columns.filter((c) => c.value);
  const clear = () => table.setColumnFilters([]);
  const open = (r) => (e) => { if (!e.target.closest("a, button, input, label")) onRow(r); };
  if (!rows.length && empty) return empty.__html != null ? <div dangerouslySetInnerHTML={empty} /> : empty;
  return (<div ref={wrap} data-slot="data-table" className={cn("data-table", className)}>
    {sortable.length > 0 && <div className="tw:flex tw:items-center tw:gap-2 tw:px-4 tw:py-3 tw:sm:hidden">
      <span id={`${id}-sort-label`} className="sr-only">Sort by</span>
      <Select id={`${id}-sort`} label="Sort by" value={sorted?.id ?? ""} options={[["", "Sort by"], ...sortable.map((c) => [c.id, c.header])]} onChange={(v) => table.setSorting(v ? [{ id: v, desc: !!columns.find((c) => c.id === v).right }] : [])} />
      {can.length > 0 && <Popover.Root><Popover.Trigger render={<Button icon="filter">{filters.length ? `Filter (${filters.length})` : "Filter"}</Button>} />
        <Popup label={`Filter ${caption}`}>{can.map((c) => <div key={c.id} className="tw:flex tw:flex-col tw:gap-1"><Title>{c.columnDef.meta.header}</Title><Filter column={c} rows={rows} /></div>)}</Popup></Popover.Root>}
    </div>}
    {filters.length > 0 && <div role="status" className="tw:flex tw:items-center tw:gap-2 tw:border-0 tw:border-b tw:border-solid tw:border-border tw:px-4 tw:py-1.5 tw:text-sm tw:text-muted-foreground">{shown.length} of {rows.length} shown
      <Button size="sm" variant="ghost" onClick={clear}>Clear filters</Button></div>}
    <div className="table-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="table">
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{cols.map((col) => {
          const c = col.columnDef.meta, now = col.getIsSorted(), active = col.getIsFiltered();
          return (
            <th key={col.id} scope="col" className={cn(c.right && "r", c.width)} aria-sort={c.value ? (now ? (now === "asc" ? "ascending" : "descending") : "none") : undefined}>
              {!c.value ? c.header : <span className={cn("tw:inline-flex tw:max-w-full tw:items-center tw:gap-1", c.right && "tw:flex-row-reverse")}>
                <button type="button" onClick={col.getToggleSortingHandler()} className={cn(HEAD, "tw:group tw:min-h-6 tw:min-w-6 tw:gap-1 tw:p-0 tw:whitespace-normal tw:text-start tw:text-sm tw:font-medium", c.right && "tw:flex-row-reverse", now && "tw:text-foreground")}>{c.header}<Arrow now={now} /></button>
                {col.getCanFilter() && <Popover.Root><Popover.Trigger aria-label={`Filter by ${c.header}`} data-active={active || undefined} className={cn(HEAD, "tw:size-6 tw:shrink-0 tw:justify-center tw:p-0 tw:text-faint tw:hover:bg-raised tw:data-active:bg-primary-soft tw:data-active:text-primary tw:data-popup-open:bg-raised")}><Icon name="filter" className="tw:size-3.5" /></Popover.Trigger>
                  <Popup label={`Filter by ${c.header}`}><Title>{c.header}</Title><Filter column={col} rows={rows} />{active && <Clear onClick={() => col.setFilterValue(undefined)} />}</Popup></Popover.Root>}
              </span>}
            </th>);
        })}</tr></thead>
        <tbody>{shown.map((r) => <tr key={r.id} className={onRow || rowLink ? "row-link" : undefined} onClick={onRow && open(r.original)}>{columns.map((c) => (c.html
          ? <td key={c.id} className={c.right ? "r" : undefined} data-label={c.header} dangerouslySetInnerHTML={{ __html: c.html(r.original) }} />
          : <td key={c.id} className={c.right ? "r" : undefined} data-label={c.header}>{c.cell(r.original)}</td>))}</tr>)}
          {!shown.length && <tr><td colSpan={columns.length}><span className="tw:text-muted-foreground">Nothing matches the filters.</span></td></tr>}</tbody>
      </table>
    </div>
  </div>);
}
