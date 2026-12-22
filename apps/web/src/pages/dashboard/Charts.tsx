import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtNumber } from "../../lib/format";
import {
  findingsChartSummary,
  volumeChartSummary,
  type SeverityDatum,
  type SeverityKey,
  type VolumePoint,
} from "./helpers";

interface TooltipEntry {
  name?: string | number;
  value?: unknown;
  color?: string;
}

interface ChartTooltipProps {
  active?: boolean;
  payload?: readonly TooltipEntry[];
  label?: string | number;
}

function formatTooltipValue(value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) return fmtNumber(value);
  if (value === null || value === undefined) return "—";
  return String(value);
}

function ChartTooltip({ active, payload, label }: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-pop">
      {label !== undefined && label !== null ? (
        <p className="mb-1 font-semibold text-text">{String(label)}</p>
      ) : null}
      <ul className="space-y-1">
        {payload.map((entry, index) => (
          <li key={`${String(entry.name ?? "value")}-${index}`} className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: entry.color ?? "var(--accent)" }}
            />
            <span className="text-muted">{String(entry.name ?? "Value")}</span>
            <span className="ml-auto pl-3 font-medium tabular text-text">
              {formatTooltipValue(entry.value)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

const VOLUME_LEGEND = [
  { label: "Documents", color: "var(--accent)" },
  { label: "Completed", color: "var(--success)" },
  { label: "Failed", color: "var(--danger)" },
] as const;

export interface VolumeChartProps {
  series: readonly VolumePoint[];
}

export function VolumeChart({ series }: VolumeChartProps) {
  const summary = volumeChartSummary(series);
  return (
    <div data-testid="dashboard-volume-chart">
      <div role="img" aria-label={summary} className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={[...series]} margin={{ top: 8, right: 8, left: -18, bottom: 0 }} barGap={2}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="label"
              tickLine={false}
              axisLine={{ stroke: "var(--border)" }}
              tick={{ fill: "var(--muted)", fontSize: 12 }}
              interval="preserveStartEnd"
              minTickGap={16}
            />
            <YAxis
              allowDecimals={false}
              tickLine={false}
              axisLine={false}
              tick={{ fill: "var(--muted)", fontSize: 12 }}
              width={32}
            />
            <Tooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--raised)", fillOpacity: 0.7 }}
              content={(props) => (
                <ChartTooltip
                  active={props.active}
                  label={props.label}
                  payload={props.payload as unknown as readonly TooltipEntry[] | undefined}
                />
              )}
            />
            <Bar
              dataKey="documents"
              name="Documents"
              fill="var(--accent)"
              radius={[3, 3, 0, 0]}
              maxBarSize={16}
              isAnimationActive={false}
            />
            <Bar
              dataKey="completed"
              name="Completed"
              fill="var(--success)"
              radius={[3, 3, 0, 0]}
              maxBarSize={16}
              isAnimationActive={false}
            />
            <Bar
              dataKey="failed"
              name="Failed"
              fill="var(--danger)"
              radius={[3, 3, 0, 0]}
              maxBarSize={16}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <ul className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        {VOLUME_LEGEND.map((item) => (
          <li key={item.label} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="h-2.5 w-2.5 rounded-sm"
              style={{ backgroundColor: item.color }}
            />
            {item.label}
          </li>
        ))}
      </ul>

      <details className="mt-3 text-sm">
        <summary className="inline-flex min-h-6 cursor-pointer items-center text-xs font-medium text-muted hover:text-text">
          View data table
        </summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-xs">
            <caption className="sr-only">Daily document volume for the selected period</caption>
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th scope="col" className="py-1.5 pr-3 font-medium">
                  Day
                </th>
                <th scope="col" className="py-1.5 pr-3 text-right font-medium">
                  Documents
                </th>
                <th scope="col" className="py-1.5 pr-3 text-right font-medium">
                  Completed
                </th>
                <th scope="col" className="py-1.5 text-right font-medium">
                  Failed
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {series.map((point) => (
                <tr key={point.date}>
                  <th scope="row" className="py-1.5 pr-3 font-normal text-text">
                    {point.label}
                  </th>
                  <td className="py-1.5 pr-3 text-right tabular text-text">
                    {fmtNumber(point.documents)}
                  </td>
                  <td className="py-1.5 pr-3 text-right tabular text-text">
                    {fmtNumber(point.completed)}
                  </td>
                  <td className="py-1.5 text-right tabular text-text">{fmtNumber(point.failed)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

const SEVERITY_FILL: Record<SeverityKey, string> = {
  error: "var(--danger)",
  warning: "var(--warning)",
  info: "var(--info)",
};

export interface FindingsChartProps {
  series: readonly SeverityDatum[];
}

export function FindingsChart({ series }: FindingsChartProps) {
  const summary = findingsChartSummary(series);
  const total = series.reduce((sum, item) => sum + item.count, 0);
  const chartData = series.map((item) => ({
    ...item,
    axisLabel: `${item.label} (${fmtNumber(item.count)})`,
  }));

  return (
    <div data-testid="dashboard-findings-chart">
      {total === 0 ? (
        <p className="flex min-h-[160px] items-center justify-center rounded-lg border border-dashed border-border bg-raised/40 px-4 text-sm text-muted">
          No open findings.
        </p>
      ) : (
        <>
          <div role="img" aria-label={summary} className="h-[168px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                layout="vertical"
                data={chartData}
                margin={{ top: 4, right: 12, left: 4, bottom: 4 }}
              >
                <XAxis type="number" hide allowDecimals={false} />
                <YAxis
                  type="category"
                  dataKey="axisLabel"
                  width={88}
                  tickLine={false}
                  axisLine={false}
                  tick={{ fill: "var(--muted)", fontSize: 12 }}
                />
                <Tooltip
                  isAnimationActive={false}
                  cursor={{ fill: "var(--raised)", fillOpacity: 0.7 }}
                  content={(props) => (
                    <ChartTooltip
                      active={props.active}
                      label={props.label}
                      payload={props.payload as unknown as readonly TooltipEntry[] | undefined}
                    />
                  )}
                />
                <Bar
                  dataKey="count"
                  name="Open findings"
                  barSize={18}
                  radius={[0, 4, 4, 0]}
                  isAnimationActive={false}
                >
                  {chartData.map((item) => (
                    <Cell key={item.key} fill={SEVERITY_FILL[item.key]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <details className="mt-3 text-sm">
            <summary className="inline-flex min-h-6 cursor-pointer items-center text-xs font-medium text-muted hover:text-text">
              View data table
            </summary>
            <div className="mt-2">
              <table className="w-full text-xs">
                <caption className="sr-only">Open findings by severity</caption>
                <thead>
                  <tr className="border-b border-border text-left text-muted">
                    <th scope="col" className="py-1.5 pr-3 font-medium">
                      Severity
                    </th>
                    <th scope="col" className="py-1.5 text-right font-medium">
                      Open findings
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {series.map((item) => (
                    <tr key={item.key}>
                      <th scope="row" className="py-1.5 pr-3 font-normal text-text">
                        {item.label}
                      </th>
                      <td className="py-1.5 text-right tabular text-text">
                        {fmtNumber(item.count)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
