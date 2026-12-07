import type { Position } from "@/lib/curation";
import { OrgPicker } from "./OrgPicker";
import { PeriodPicker } from "./PeriodPicker";
import { MUTED, RULE, SURFACE, input } from "./ui";

export const ORG_LIST = "org-options";

/**
 * One office, as every form that takes offices writes it: the figure editor
 * and "Jadikan tokoh". Fields stack one under another, so on a phone each
 * gets the full width to type and read in. Each row submits exactly one
 * pos_role, pos_org, pos_org_short and pos_period, so the columns line up.
 */
export function PositionRow({ position: p, index, filled }: { position: Position; index: number; filled: boolean }) {
  const main = index === 0;
  const field = { fontSize: 11, fontWeight: 700, color: MUTED, display: "grid", gap: 3 } as const;
  return (
    <div
      style={{
        display: "grid", gap: 10, padding: "10px 12px", background: SURFACE, minWidth: 0,
        border: main ? "1.5px solid var(--color-ink)" : `1px ${filled ? "solid" : "dashed"} ${filled ? RULE : "var(--color-parchment-dark)"}`,
      }}
    >
      <div style={{ fontSize: 10.5, fontWeight: 700, letterSpacing: "0.12em", textTransform: "uppercase", color: main ? "var(--color-clay)" : MUTED }}>
        {main ? "Jabatan utama" : filled ? `Jabatan ${index + 1}` : "Tambah jabatan"}
      </div>
      <label style={field}>
        Jabatan
        <input name="pos_role" defaultValue={p.role} placeholder={main ? "mis. Ketua" : ""} style={{ ...input, width: "100%", fontWeight: main ? 600 : 400 }} />
      </label>
      <div style={field}>
        <span>Lembaga / organisasi</span>
        <OrgPicker listId={ORG_LIST} defaultValue={p.org} placeholder={main ? "Cari lembaga, mis. MPR atau Kabinet Merah Putih" : undefined} />
      </div>
      <div style={field}>
        <span>Periode</span>
        <PeriodPicker defaultValue={p.period} main={main} />
      </div>
    </div>
  );
}
