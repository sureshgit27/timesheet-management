export default function DataTable({ columns, rows, caption, rowKey = row => row.id }) {
  return <div className="table-scroll">
    <table className="data-table">
      <caption className="sr-only">{caption}</caption>
      <thead><tr>{columns.map(column => <th key={column.key} scope="col" className={column.align === 'right' ? 'text-right' : ''}>{column.label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={rowKey(row)}>{columns.map(column =>
        <td key={column.key} className={column.align === 'right' ? 'text-right tabular-nums' : ''}>
          {column.render ? column.render(row) : row[column.key] ?? '—'}
        </td>)}</tr>)}</tbody>
    </table>
  </div>
}
