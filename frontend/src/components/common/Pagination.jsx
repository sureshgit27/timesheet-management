import { ChevronLeft, ChevronRight } from 'lucide-react'

export default function Pagination({ page, pageSize, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const start = total ? (page - 1) * pageSize + 1 : 0
  const end = Math.min(page * pageSize, total)
  return <footer className="pagination">
    <span className="muted">{start}–{end} of {total} records</span>
    <div className="pagination-controls">
      <button type="button" className="button secondary icon-button" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={18} /></button>
      <span className="page-label">Page {page} of {pages}</span>
      <button type="button" className="button secondary icon-button" aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={18} /></button>
    </div>
  </footer>
}
