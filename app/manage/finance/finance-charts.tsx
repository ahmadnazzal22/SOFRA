"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import s from "./finance-command-center.module.css";

export type FinanceChartDatum = {
  label: string;
  value: number;
  display: string;
};

const SLICE_COLORS = ["#c98a2b", "#5a3d7a", "#1f5a34"];

/**
 * Charts are presentational only. Every datum is supplied by the dashboard
 * from ledger-derived API values; no placeholder or synthetic figure is used.
 */
export function FinanceTrendChart({
  data,
  label,
}: {
  data: FinanceChartDatum[];
  label: string;
}) {
  if (!data.length) {
    return <p className={s.empty}>لا توجد بيانات كافية لرسم المؤشرات.</p>;
  }

  return (
    <>
      <div className={s.chartFrame} dir="ltr" role="img" aria-label={label}>
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
            <CartesianGrid stroke="#e2d3bd" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 11 }} interval={0} />
            <YAxis tick={{ fontSize: 11 }} width={56} />
            <Tooltip cursor={{ fill: "#f8e6c4" }} />
            <Bar dataKey="value" name="JOD" fill="#c98a2b" radius={[6, 6, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className={s.srOnly}>
        <caption>{label}</caption>
        <thead>
          <tr>
            <th>المؤشر</th>
            <th>القيمة</th>
          </tr>
        </thead>
        <tbody>
          {data.map((datum) => (
            <tr key={datum.label}>
              <td>{datum.label}</td>
              <td dir="ltr">{datum.display}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function FinanceCompositionChart({
  data,
  label,
}: {
  data: FinanceChartDatum[];
  label: string;
}) {
  const hasValue = data.some((datum) => datum.value > 0);
  if (!data.length || !hasValue) {
    return <p className={s.empty}>لا توجد أرصدة مستحقة لعرضها.</p>;
  }

  return (
    <>
      <div className={s.chartFrame} dir="ltr" role="img" aria-label={label}>
        <ResponsiveContainer width="100%" height={240}>
          <PieChart>
            <Pie
              data={data}
              dataKey="value"
              nameKey="label"
              cx="50%"
              cy="50%"
              innerRadius={52}
              outerRadius={86}
              paddingAngle={3}
            >
              {data.map((datum, index) => (
                <Cell key={datum.label} fill={SLICE_COLORS[index % SLICE_COLORS.length]} />
              ))}
            </Pie>
            <Tooltip />
            <Legend />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <table className={s.srOnly}>
        <caption>{label}</caption>
        <thead>
          <tr>
            <th>الطرف</th>
            <th>القيمة</th>
          </tr>
        </thead>
        <tbody>
          {data.map((datum) => (
            <tr key={datum.label}>
              <td>{datum.label}</td>
              <td dir="ltr">{datum.display}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
