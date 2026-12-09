import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
} from 'recharts'

export interface AttendancePoint {
  date: string
  check_ins: number
}

export function AttendanceChart({ data }: { data: AttendancePoint[] }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
        <defs>
          <linearGradient id="visitsFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#278568" stopOpacity={0.19} />
            <stop offset="95%" stopColor="#278568" stopOpacity={0.01} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="#eef1ef" vertical={false} />
        <XAxis
          dataKey="date"
          tickLine={false}
          axisLine={false}
          tick={{ fill: '#929a96', fontSize: 11 }}
          tickFormatter={(value: string) => {
            const date = new Date(`${value}T00:00:00`)
            return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(date)
          }}
        />
        <Tooltip contentStyle={{ borderRadius: 12, borderColor: '#e8eeea', fontSize: 12 }} />
        <Area
          type="monotone"
          dataKey="check_ins"
          name="Visits"
          stroke="#278568"
          strokeWidth={2.5}
          fill="url(#visitsFill)"
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}
