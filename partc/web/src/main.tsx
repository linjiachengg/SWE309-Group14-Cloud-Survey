import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import Home from './Home'
import Survey from './Survey'
import Dashboard from './Dashboard'

const path = window.location.pathname
const Page = path === '/admin' ? Dashboard : path === '/survey' ? Survey : Home
document.title = (path === '/admin' ? 'Staff access' : path === '/survey' ? 'Service rating' : 'Customer satisfaction') + ' · Company A'
// Re-read session state on browser history restores. Never revive an unlocked staff page.
addEventListener('pageshow', event => { if (event.persisted) location.reload() })
createRoot(document.getElementById('root')!).render(<StrictMode><Page /></StrictMode>)
