import type { CaptureProfile } from "./capture-settings";
import { Pick, useRecords } from "./shared";

export function CaptureProfilePicker({
  value,
  onChange,
}: {
  value?: string;
  onChange: (profile: CaptureProfile | null) => void;
}) {
  const profiles = useRecords<CaptureProfile[]>(
    "configuration/capture-profiles/",
  );
  return (
    <div className="space-y-2">
      <Pick
        label="Capture profile"
        value={value || ""}
        onChange={(id) =>
          onChange(
            profiles.data?.find((profile) => profile.id === Number(id)) || null,
          )
        }
        choices={(profiles.data || [])
          .filter((p) => p.is_active)
          .map((p) => ({ value: p.id, label: p.name }))}
      />
      {profiles.isError ? (
        <p className="text-xs">
          Capture profiles unavailable. Retry by reopening the form or continue
          without a profile.
        </p>
      ) : (
        <p className="text-xs text-muted-foreground">
          Applies filing defaults and saves the profile's OCR settings with the
          document.
        </p>
      )}
    </div>
  );
}
