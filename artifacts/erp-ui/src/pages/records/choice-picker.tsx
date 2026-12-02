import { useId, useState, type ReactNode } from "react";
import { Check, ChevronsUpDown, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/** Local lists filter in place; remote lists supply their own search and paging. */
export function ChoicePicker({
  id, label, value, onChange, choices, optional = true, name, invalid,
  search, onSearchChange, footer, loading = false, selectedLabel,
  multipleValues, onMultipleChange, selectedChoices = [],
}: {
  id: string;
  label: string;
  value?: string | number | null;
  onChange: (value: string) => void;
  choices: Array<{ value: string | number; label: string }>;
  optional?: boolean;
  name?: string;
  invalid?: boolean;
  search?: string;
  onSearchChange?: (value: string) => void;
  footer?: ReactNode;
  loading?: boolean;
  selectedLabel?: string;
  multipleValues?: string[];
  onMultipleChange?: (values: string[]) => void;
  selectedChoices?: Array<{ value: string | number; label: string }>;
}) {
  const [open, setOpen] = useState(false);
  const [localSearch, setLocalSearch] = useState("");
  const popupId = useId();
  const current = value == null ? "" : String(value);
  const selected = choices.find((choice) => String(choice.value) === current);
  const multiple = multipleValues !== undefined;
  const options = !multiple && optional && !choices.some((choice) => String(choice.value) === "")
    ? [{ value: "", label: "Not set" }, ...choices]
    : choices;
  return (
    <>
      {name && <input type="hidden" name={name} value={current} />}
      <Popover open={open} onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setLocalSearch("");
          onSearchChange?.("");
        }
      }}>
        <PopoverTrigger asChild>
          <Button id={id} type="button" variant="outline" role="combobox"
            aria-label={label} aria-expanded={open} aria-controls={open ? popupId : undefined}
            aria-haspopup="dialog" aria-invalid={invalid}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                setOpen(true);
              }
            }}
            className="w-full min-w-0 justify-between bg-background font-normal">
            <span className="truncate">{multiple ? (multipleValues.length ? `${multipleValues.length} selected` : "No parent (root)")
              : selected?.label || (current ? selectedLabel || "Selected item" : "Not set")}</span>
            <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent id={popupId} aria-label={`${label} choices`} align="start" className="w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-1rem)] p-0">
          <Command label={`Search ${label.toLowerCase()}`} shouldFilter={!onSearchChange}>
            <CommandInput aria-label={`Search ${label.toLowerCase()}`}
              placeholder={`Search ${label.toLowerCase()}...`}
              value={search ?? localSearch} onValueChange={onSearchChange ?? setLocalSearch} />
            <CommandList label={label} aria-busy={loading} aria-multiselectable={multiple || undefined}
              className="max-h-[min(300px,40vh)] overscroll-contain">
              <CommandEmpty>{loading ? "Finding choices..." : "No matching choices."}</CommandEmpty>
              {options.map((choice) => (
                <CommandItem key={String(choice.value)} value={String(choice.value) || "__none__"}
                  aria-checked={multiple ? multipleValues.includes(String(choice.value)) : undefined}
                  keywords={[choice.label]} onSelect={() => {
                    if (multiple) {
                      const next = String(choice.value);
                      onMultipleChange?.(multipleValues.includes(next) ? multipleValues.filter((id) => id !== next) : [...multipleValues, next]);
                      return;
                    }
                    onChange(String(choice.value));
                    setOpen(false);
                    setLocalSearch("");
                    onSearchChange?.("");
                  }}>
                  <Check className={(multiple ? multipleValues.includes(String(choice.value)) : current === String(choice.value)) ? "opacity-100" : "opacity-0"} />
                  <span className="min-w-0 whitespace-normal break-words">{choice.label}</span>
                </CommandItem>
              ))}
            </CommandList>
          </Command>
          {footer && <div className="border-t p-2">{footer}</div>}
          {multiple && <div className="border-t p-2 text-right"><Button type="button" size="sm" variant="outline"
            onClick={() => { setOpen(false); onSearchChange?.(""); }}>Done</Button></div>}
        </PopoverContent>
      </Popover>
      {multiple && multipleValues.length > 0 && <ul className="flex min-w-0 flex-wrap gap-1" aria-label={`Selected ${label.toLowerCase()}`}>
        {multipleValues.map((value) => {
          const text = [...selectedChoices, ...choices].find((choice) => String(choice.value) === value)?.label || `Classification ${value}`;
          return <li key={value} className="flex min-w-0 max-w-full items-center gap-1 rounded border bg-muted px-2 py-1 text-xs font-normal">
            <span className="min-w-0 break-words">{text}</span><button type="button" className="shrink-0 rounded p-1 hover:bg-background"
              aria-label={`Remove ${text}`} onClick={() => onMultipleChange?.(multipleValues.filter((id) => id !== value))}><X size={12} /></button>
          </li>;
        })}
      </ul>}
    </>
  );
}
