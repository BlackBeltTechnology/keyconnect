// The Models and People filters above every metrics page: tick any number of each; nothing ticked = all.
import { count } from "../lib/format.js";
import { Button } from "../plugin/ui/button.jsx";
import { MultiSelect } from "../plugin/ui/multi-select.jsx";

const NONE = { models: [], people: [] };
/** Tick models, by id ("provider/model"). */
export const ModelSelect = ({ ids, value, onChange }) => <MultiSelect label="Models" all="All models" count={(n) => count(n, "model")} value={value} onChange={onChange} options={ids.map((m) => ({ value: m, label: m.split("/").pop(), hint: m.split("/")[0] }))} />;

/** `options`: GET /api/web/kpi/filters (null while loading); `people`: false on scope "Me". */
export function Filters({ options, picked, onPick, people }) {
  const o = options || NONE, any = picked.models.length > 0 || (people && picked.people.length > 0);
  return (
    <div className="tw:flex tw:flex-wrap tw:items-center tw:gap-2">
      <ModelSelect ids={o.models} value={picked.models} onChange={(models) => onPick({ models })} />
      {people && <MultiSelect label="People" all="All people" icon="users" count={(n) => count(n, "person", "people")} value={picked.people} onChange={(list) => onPick({ people: list })} options={o.people.map((p) => ({ value: p.user_id, label: p.name }))} />}
      {any && <Button variant="ghost" icon="x" onClick={() => onPick(NONE)}>Clear</Button>}
    </div>
  );
}
