import { useCallback, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { Brain, FolderOpen, Lock, RefreshCw, Search } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import { BRAIN_FOLDERS, BRAIN_LIFECYCLE_STATES } from '../types'
import type { BrainNote, Connection } from '../types'

export function BrainPage({ connection }: { connection: Connection }) {
  const [notes, setNotes] = useState<BrainNote[]>([])
  const [searchResults, setSearchResults] = useState<BrainNote[] | null>(null)
  const [selectedFolder, setSelectedFolder] = useState<string>('ALL')
  const [selectedNote, setSelectedNote] = useState<BrainNote | null>(null)
  const [query, setQuery] = useState('')
  const [searchMode, setSearchMode] = useState<'hybrid' | 'lexical' | 'semantic'>('hybrid')
  const [lifecycleFilter, setLifecycleFilter] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [searching, setSearching] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const resp = await api<unknown>(connection, '/nexus/brain')
      const items = asArray<BrainNote>(resp, 'notes', 'items')
      setNotes(items)
      setSelectedNote(prev => prev ?? items[0] ?? null)
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const folderCounts = useMemo(() => {
    const counts = new Map<string, number>()
    BRAIN_FOLDERS.forEach(folder => counts.set(folder, 0))
    notes.forEach(note => {
      counts.set(note.folder, (counts.get(note.folder) ?? 0) + 1)
    })
    return counts
  }, [notes])

  const displayedNotes = useMemo(() => {
    const base = searchResults ?? notes
    return base.filter(note => {
      if (selectedFolder !== 'ALL' && note.folder !== selectedFolder) return false
      if (lifecycleFilter && note.lifecycle_state.toLowerCase() !== lifecycleFilter.toLowerCase()) return false
      return true
    })
  }, [notes, searchResults, selectedFolder, lifecycleFilter])

  async function syncCorpBrain() {
    setSyncing(true)
    setNotice('')
    setError('')
    try {
      await api(connection, '/nexus/brain/sync', json('POST', {}))
      setNotice('Synced read-only LARP-Corporation-Brain reference index into LARP-Nexus-Brain.')
      setSearchResults(null)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setSyncing(false)
    }
  }

  async function handleSearch(event: FormEvent) {
    event.preventDefault()
    const trimmed = query.trim()
    if (!trimmed) {
      setSearchResults(null)
      return
    }
    setSearching(true)
    setError('')
    try {
      const params = new URLSearchParams({
        q: trimmed,
        mode: searchMode,
        limit: '25',
      })
      if (lifecycleFilter) params.set('lifecycle_filter', lifecycleFilter)
      const resp = await api<unknown>(connection, `/nexus/brain/search?${params.toString()}`)
      const hits = asArray<BrainNote>(resp, 'results', 'notes', 'items')
      setSearchResults(hits)
      if (hits[0]) setSelectedNote(hits[0])
    } catch (err) {
      setError(getError(err))
    } finally {
      setSearching(false)
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Organizational Brain"
        subtitle="LARP-Nexus-Brain 11-folder Obsidian-compatible Markdown vault with FTS5 lexical + semantic hybrid search."
        badge={<StatusPill label="modifies_model_weights: false" tone="cyan" />}
        actions={
          <div className="nx-action-row">
            <button type="button" className="nx-btn" onClick={() => void load()}>
              <RefreshCw size={14} /> Refresh
            </button>
            <button
              type="button"
              className="nx-btn nx-btn-primary"
              disabled={syncing}
              onClick={() => void syncCorpBrain()}
            >
              <FolderOpen size={14} /> {syncing ? 'Syncing…' : 'Sync Read-Only Corp Brain'}
            </button>
          </div>
        }
      />

      <div className="nx-guarantee-banner">
        <Lock size={16} />
        <div>
          <strong>Explicit Weight Isolation Notice — modifies_model_weights: false</strong>
          <p>
            Organizational Brain notes, MNEMOS lessons, and Corporation read-only references live purely in Markdown + SQLite FTS5.
            Writing or promoting notes never modifies model weights.
          </p>
        </div>
      </div>

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-card">
        <form className="nx-search-bar" onSubmit={handleSearch}>
          <Search size={16} />
          <input
            type="search"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Hybrid lexical + semantic search across LARP-Nexus-Brain..."
          />
          <select value={searchMode} onChange={e => setSearchMode(e.target.value as 'hybrid' | 'lexical' | 'semantic')}>
            <option value="hybrid">Hybrid (FTS5 + Semantic)</option>
            <option value="lexical">Lexical (FTS5)</option>
            <option value="semantic">Semantic (Embeddings)</option>
          </select>
          <select value={lifecycleFilter} onChange={e => setLifecycleFilter(e.target.value)}>
            <option value="">All Lifecycle States</option>
            {[...BRAIN_LIFECYCLE_STATES, 'ReadOnly'].map(st => (
              <option key={st} value={st}>{st}</option>
            ))}
          </select>
          <button type="submit" className="nx-btn nx-btn-primary" disabled={searching}>
            {searching ? 'Searching…' : 'Search'}
          </button>
          {searchResults !== null && (
            <button
              type="button"
              className="nx-btn"
              onClick={() => {
                setQuery('')
                setSearchResults(null)
              }}
            >
              Clear
            </button>
          )}
        </form>
      </section>

      <div className="nx-brain-layout">
        <aside className="nx-card nx-folder-rail">
          <div className="nx-section-head">
            <h2>11 Vault Folders</h2>
            <span className="nx-mono nx-faint">{notes.length}</span>
          </div>
          <button
            type="button"
            className={`nx-folder-btn ${selectedFolder === 'ALL' ? 'selected' : ''}`}
            onClick={() => setSelectedFolder('ALL')}
          >
            <span>All Folders</span>
            <span className="nx-mono">{notes.length}</span>
          </button>
          {BRAIN_FOLDERS.map(folder => (
            <button
              key={folder}
              type="button"
              className={`nx-folder-btn ${selectedFolder === folder ? 'selected' : ''}`}
              onClick={() => setSelectedFolder(folder)}
            >
              <span className="nx-mono">{folder}</span>
              <span className="nx-mono">{folderCounts.get(folder) ?? 0}</span>
            </button>
          ))}
        </aside>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>{searchResults !== null ? `Search Results (${displayedNotes.length})` : `Vault Notes (${displayedNotes.length})`}</h2>
              <p>{selectedFolder === 'ALL' ? 'All 11 LARP-Nexus-Brain folders' : selectedFolder}</p>
            </div>
            <Brain size={16} />
          </div>
          {displayedNotes.length ? (
            <div className="nx-note-list">
              {displayedNotes.map(note => (
                <button
                  key={note.id}
                  type="button"
                  className={`nx-note-row ${selectedNote?.id === note.id ? 'selected' : ''}`}
                  onClick={() => setSelectedNote(note)}
                >
                  <div className="nx-note-row-top">
                    <strong>{note.title}</strong>
                    <StatusPill label={note.lifecycle_state} />
                  </div>
                  <small className="nx-mono nx-faint">
                    {note.folder} / {note.slug} · modifies_model_weights: {Boolean(note.modifies_model_weights) ? 'true' : 'false'}
                  </small>
                </button>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={Brain}
              title="No matching vault notes"
              description="Sync the read-only Corporation Brain or launch a mission so MNEMOS records structured lessons."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Note Inspector</h2>
              <p>Provenance, wikilinks & weight-isolation verification</p>
            </div>
          </div>
          {selectedNote ? (
            <div className="nx-stack">
              <div className="nx-title-row">
                <h3>{selectedNote.title}</h3>
                <StatusPill label={selectedNote.lifecycle_state} />
              </div>
              <dl className="nx-kv">
                <div><dt>Relative Path</dt><dd className="nx-mono">{selectedNote.rel_path}</dd></div>
                <div><dt>Provenance</dt><dd>{selectedNote.source_provenance || '—'}</dd></div>
                <div><dt>modifies_model_weights</dt><dd className="nx-mono">{String(Boolean(selectedNote.modifies_model_weights))}</dd></div>
                <div><dt>Content SHA-256</dt><dd className="nx-mono">{selectedNote.content_sha256 ? selectedNote.content_sha256.slice(0, 16) : '—'}</dd></div>
                <div><dt>Updated</dt><dd className="nx-mono">{formatTime(selectedNote.updated_at)}</dd></div>
              </dl>
              <div className="nx-code-box">
                <div className="nx-code-head"><span>Content Excerpt</span></div>
                <pre>{selectedNote.content || selectedNote.content_excerpt || 'Empty note body.'}</pre>
              </div>
              {(() => {
                const links = parseJsonField<string[]>(selectedNote.links, selectedNote.links_json, [])
                return links.length ? (
                  <div className="nx-chip-list">
                    {links.map(l => <span key={l} className="nx-chip nx-mono">[[{l}]]</span>)}
                  </div>
                ) : null
              })()}
            </div>
          ) : (
            <EmptyState
              icon={Brain}
              title="Select a note"
              description="Choose any note from the vault list to inspect its metadata and provenance."
            />
          )}
        </section>
      </div>
    </div>
  )
}
