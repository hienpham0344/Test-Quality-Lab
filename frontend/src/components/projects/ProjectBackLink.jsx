import { ArrowLeft } from 'lucide-react'
import { Link } from 'react-router-dom'

export function ProjectBackLink() {
  return (
    <Link to="/projects"
      className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm font-medium text-zinc-200 hover:bg-carbon-800 hover:text-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]">
      <ArrowLeft size={16} aria-hidden="true" />
      Back to projects
    </Link>
  )
}
