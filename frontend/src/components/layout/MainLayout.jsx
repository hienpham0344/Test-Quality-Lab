import { Outlet } from 'react-router-dom'
import Header from './Header'
import Footer from './Footer'

export default function MainLayout({ signedIn, signingOut, onSignOut }) {
  return (
    <div className="flex min-h-dvh flex-col bg-carbon-950 text-zinc-100">
      <Header signedIn={signedIn} signingOut={signingOut} onSignOut={onSignOut} />
      <main className="flex-1">
        <Outlet />
      </main>
      <Footer />
    </div>
  )
}
