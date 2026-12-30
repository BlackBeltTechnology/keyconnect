import { cn } from "./cn.js";
import { Icon } from "./icon.jsx";

export const Input = ({ className, ...props }) => (
  <input data-slot="input" autoComplete="off" {...props} className={cn("tw:box-border tw:h-8.5 tw:w-full tw:min-w-0 tw:rounded-md tw:border tw:border-solid tw:border-input tw:bg-surface tw:px-3 tw:text-md tw:text-foreground tw:placeholder:text-faint tw:focus-visible:outline-2 tw:focus-visible:outline-offset-1 tw:focus-visible:outline-ring tw:aria-invalid:border-destructive tw:max-sm:min-h-11", className)} />
);

export const FieldError = ({ id, children }) => <span id={id} data-slot="field-error" role="alert" className="tw:flex tw:items-start tw:gap-1 tw:text-xs tw:text-destructive"><Icon name="alert-circle" className="tw:mt-px" />{children}</span>;

/** Label, control, hint and error (shadcn/ui Field). A text field unless `children` holds another control. */
export function Field({ id, label, optional, hint, error, children, className, ...input }) {
  return (
    <div data-slot="field" className={cn("tw:flex tw:min-w-0 tw:flex-col tw:gap-1", className)}>
      <label id={`${id}-label`} htmlFor={id} className="tw:text-sm tw:font-medium">{label}{optional && <span className="tw:font-normal tw:text-faint"> (optional)</span>}</label>
      {children || <Input id={id} aria-invalid={error ? true : undefined} aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined} {...input} />}
      {hint && <span id={`${id}-hint`} className="tw:text-xs tw:text-muted-foreground">{hint}</span>}
      {error && <FieldError id={`${id}-err`}>{error}</FieldError>}
    </div>
  );
}
