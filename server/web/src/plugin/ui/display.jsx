// Badge, alert, details list and the table frame shared with the other pages (public/styles/components.css `.table`).
import { cn } from "./cn.js";
import { Icon } from "./icon.jsx";

const TONE = { danger: "tw:bg-destructive-tint tw:text-destructive", warn: "tw:bg-warning-tint tw:text-warning" };
export const Badge = ({ tone, icon, children }) => <span data-slot="badge" className={cn("tw:inline-flex tw:w-fit tw:items-center tw:gap-1 tw:rounded-sm tw:bg-raised tw:px-2 tw:py-0.5 tw:text-xs tw:font-medium tw:whitespace-nowrap", TONE[tone])}>{icon && <Icon name={icon} className="tw:size-3.5" />}{children}</span>;

export const Alert = ({ tone = "warn", title, children }) => (
  <div data-slot="alert" role={tone === "danger" ? "alert" : "status"} className={cn("tw:flex tw:gap-3 tw:rounded-md tw:p-3 tw:text-sm", TONE[tone])}>
    <Icon name={tone === "danger" ? "alert-circle" : "alert-triangle"} className="tw:mt-0.5" />
    <div className="tw:text-foreground">{title && <strong className="tw:block tw:font-semibold">{title}</strong>}{children}</div>
  </div>
);

export const Details = ({ rows }) => <dl className="tw:m-0 tw:grid tw:grid-cols-[9rem_1fr] tw:gap-x-6 tw:gap-y-2 tw:text-sm tw:max-sm:grid-cols-1 tw:max-sm:gap-y-0">{rows.flatMap(([k, v]) => [
  <dt key={k} className="tw:text-muted-foreground">{k}</dt>, <dd key={`${k}-v`} className="tw:m-0 tw:wrap-anywhere tw:max-sm:mb-3">{v}</dd>])}</dl>;

/** columns: [{ label, right, render(row), width }] */
export function Table({ caption, columns, rows, rowKey = (r) => r.id, onRow }) {
  // a click anywhere in a row opens it; the name stays the keyboard and screen-reader target
  const open = (row) => (e) => { if (!e.target.closest("a, button, input, label")) onRow(row); };
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="table tw:w-full tw:table-fixed">
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{columns.map((c) => <th key={c.label} scope="col" className={cn(c.right && "r", c.width)}>{c.label}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={rowKey(r)} className={onRow && "row-link"} onClick={onRow && open(r)}>{columns.map((c) => <td key={c.label} className={c.right ? "r" : undefined} data-label={c.label}>{c.render(r)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
