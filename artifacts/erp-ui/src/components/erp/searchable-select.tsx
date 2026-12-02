import { useId, useState } from "react";
import { Check, ChevronsUpDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";

/** Search the complete supplied list, including names and optional search terms. */
export function SearchableSelect({
  id,
  label,
  value,
  options,
  onChange,
  placeholder = "Select an option",
  loading = false,
}: {
  id: string;
  label: string;
  value: string;
  options: Array<{
    value: string;
    label: string;
    description?: string;
    keywords?: string[];
  }>;
  onChange: (value: string) => void;
  placeholder?: string;
  loading?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const popupId = useId();
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-controls={open ? popupId : undefined}
          aria-haspopup="dialog"
          aria-busy={loading}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              setOpen(true);
            }
          }}
          className="mt-1 w-full min-w-0 justify-between bg-background font-normal"
        >
          <span className="truncate">
            {options.find((option) => option.value === value)?.label ||
              (loading ? "Loading choices..." : placeholder)}
          </span>
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        id={popupId}
        aria-label={`${label} choices`}
        align="start"
        className="w-[var(--radix-popover-trigger-width)] max-w-[calc(100vw-1rem)] p-0"
      >
        <Command label={`Search ${label.toLowerCase()}`}>
          <CommandInput
            aria-label={`Search ${label.toLowerCase()}`}
            placeholder={`Search ${label.toLowerCase()}...`}
          />
          <CommandList
            label={label}
            aria-busy={loading}
            className="max-h-[min(300px,40vh)] overscroll-contain"
          >
            <CommandEmpty>
              {loading ? "Loading choices..." : "No matching choices."}
            </CommandEmpty>
            {options.map((option) => (
              <CommandItem
                key={option.value}
                value={option.value}
                keywords={[option.label, ...(option.keywords ?? [])]}
                onSelect={() => {
                  onChange(option.value);
                  setOpen(false);
                }}
              >
                <Check
                  className={
                    value === option.value ? "opacity-100" : "opacity-0"
                  }
                />
                <span className="min-w-0 whitespace-normal break-words">
                  {option.label}
                  {option.description && (
                    <span className="block text-xs text-muted-foreground">
                      {option.description}
                    </span>
                  )}
                </span>
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
