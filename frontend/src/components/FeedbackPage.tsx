import { useCallback, useEffect, useState } from 'react';
import { fetchFeedback, postFeedback } from '../utils/api';
import type { FeedbackComment, FeedbackTopic } from '../utils/api';

const MAX_MESSAGE = 2000;

const TOPICS: Array<{ key: FeedbackTopic; label: string; color: string }> = [
  { key: 'general', label: 'General', color: 'bg-slate-100 text-slate-700' },
  { key: 'map', label: 'Pollen map', color: 'bg-emerald-100 text-emerald-800' },
  { key: 'simulations', label: 'Simulations', color: 'bg-sky-100 text-sky-800' },
  { key: 'bug', label: 'Bug report', color: 'bg-rose-100 text-rose-800' },
  { key: 'idea', label: 'Idea', color: 'bg-amber-100 text-amber-800' },
];

const topicInfo = (key: string) => TOPICS.find((t) => t.key === key) || TOPICS[0];

function timeAgo(iso: string) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return new Date(iso).toLocaleDateString();
}

export default function FeedbackPage() {
  const [comments, setComments] = useState<FeedbackComment[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [filter, setFilter] = useState<FeedbackTopic | 'all'>('all');

  const [name, setName] = useState('');
  const [topic, setTopic] = useState<FeedbackTopic>('general');
  const [message, setMessage] = useState('');
  const [website, setWebsite] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [thanks, setThanks] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    fetchFeedback()
      .then((res) => {
        setComments(res.comments);
        setLoadError(null);
      })
      .catch((e) => setLoadError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(load, [load]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!message.trim()) {
      setSubmitError('Please write a comment before submitting.');
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    try {
      const c = await postFeedback({ name: name.trim(), topic, message: message.trim(), website });
      setComments((prev) => [c, ...prev]);
      setMessage('');
      setThanks(true);
      setTimeout(() => setThanks(false), 4000);
    } catch (err: any) {
      setSubmitError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const shown = filter === 'all' ? comments : comments.filter((c) => c.topic === filter);

  return (
    <div className="h-full overflow-y-auto bg-slate-50">
      <div className="max-w-3xl mx-auto px-6 py-8 space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Comments &amp; feedback</h1>
          <p className="mt-1 text-slate-600">
            Tell us what you think of the pollen map and the wind simulations, report a problem, or
            suggest an idea. Comments are public.
          </p>
        </div>

        <form onSubmit={submit} className="bg-white rounded-xl shadow-sm border border-slate-200 p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label className="block">
              <span className="text-sm font-medium text-slate-700">Name (optional)</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={60}
                placeholder="Anonymous"
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </label>
            <label className="block">
              <span className="text-sm font-medium text-slate-700">Topic</span>
              <select
                value={topic}
                onChange={(e) => setTopic(e.target.value as FeedbackTopic)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                {TOPICS.map((t) => (
                  <option key={t.key} value={t.key}>{t.label}</option>
                ))}
              </select>
            </label>
          </div>
          <label className="block">
            <span className="text-sm font-medium text-slate-700">Comment</span>
            <textarea
              value={message}
              onChange={(e) => setMessage(e.target.value.slice(0, MAX_MESSAGE))}
              rows={5}
              placeholder="Your comment or feedback…"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
            <span className="block text-right text-xs text-slate-400">{message.length}/{MAX_MESSAGE}</span>
          </label>
          {/* Hidden from people; bots that fill every field get rejected by the server. */}
          <input
            value={website}
            onChange={(e) => setWebsite(e.target.value)}
            tabIndex={-1}
            autoComplete="off"
            aria-hidden="true"
            className="hidden"
            name="website"
          />
          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={submitting}
              className="bg-emerald-600 text-white px-5 py-2 rounded-lg font-semibold hover:bg-emerald-700 disabled:opacity-60 transition"
            >
              {submitting ? 'Posting…' : 'Post comment'}
            </button>
            {thanks && <span className="text-sm text-emerald-700">Thanks! Your comment was posted.</span>}
            {submitError && <span className="text-sm text-rose-700">{submitError}</span>}
          </div>
        </form>

        <section>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <h2 className="text-lg font-bold text-slate-900">
              {comments.length} comment{comments.length === 1 ? '' : 's'}
            </h2>
            <div className="flex flex-wrap gap-1 text-xs">
              {[{ key: 'all', label: 'All' } as const, ...TOPICS].map((t) => (
                <button
                  key={t.key}
                  onClick={() => setFilter(t.key)}
                  className={`px-2.5 py-1 rounded-full font-semibold transition ${
                    filter === t.key ? 'bg-emerald-600 text-white' : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          {loading && <p className="text-slate-500 text-sm">Loading comments…</p>}
          {loadError && (
            <p className="text-rose-700 text-sm">
              {loadError}{' '}
              <button onClick={load} className="underline">Retry</button>
            </p>
          )}
          {!loading && !loadError && shown.length === 0 && (
            <p className="text-slate-500 text-sm">No comments yet. Be the first!</p>
          )}

          <ul className="space-y-3">
            {shown.map((c) => {
              const t = topicInfo(c.topic);
              return (
                <li key={c.id} className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-semibold text-slate-900">{c.name}</span>
                    <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${t.color}`}>{t.label}</span>
                    <span className="text-slate-400 text-xs" title={new Date(c.created_at).toLocaleString()}>
                      {timeAgo(c.created_at)}
                    </span>
                  </div>
                  <p className="mt-2 text-sm text-slate-700 whitespace-pre-wrap break-words">{c.message}</p>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </div>
  );
}
