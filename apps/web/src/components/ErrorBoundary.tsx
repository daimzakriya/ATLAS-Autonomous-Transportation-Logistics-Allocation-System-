import { Component, type ErrorInfo, type ReactNode } from "react";

/** Catches render errors so one broken screen shows a recoverable message instead of a blank page.
 *  Keyed by route in App.tsx, so navigating elsewhere resets it. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("render_error", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const isChunk = /Loading chunk|Failed to fetch dynamically imported module|Importing a module script failed/i.test(error.message);
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-xl border border-red-200 bg-white p-6 text-center shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">{isChunk ? "RoadOS was updated" : "Something went wrong on this screen"}</h2>
        <p className="mt-2 text-sm text-slate-600">
          {isChunk ? "A newer version is available. Reload to continue." : "Your data is safe. Reload the page, or go back and try again."}
        </p>
        <div className="mt-4 flex justify-center gap-2">
          <button className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white" onClick={() => location.reload()}>Reload</button>
          {!isChunk && <button className="rounded-lg border px-4 py-2 text-sm" onClick={() => history.back()}>Go back</button>}
        </div>
      </div>
    );
  }
}
