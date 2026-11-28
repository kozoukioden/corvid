import { Component, type ReactNode } from "react";

/** Keeps one broken screen from blanking the whole app. */
export class Boundary extends Component<{ children: ReactNode; name: string }, { err: Error | null }> {
  state = { err: null as Error | null };
  static getDerivedStateFromError(err: Error) {
    return { err };
  }
  componentDidCatch(err: Error) {
    console.error(`[CORVID] ${this.props.name} crashed:`, err);
  }
  render() {
    if (!this.state.err) return this.props.children;
    const tr = document.documentElement.lang === "tr" || navigator.language.startsWith("tr");
    return (
      <section className="empty">
        <span className="label">{this.props.name}</span>
        <h2 className="display empty__title">{tr ? "Bu ekran bir hatayla karşılaştı." : "This screen hit an error."}</h2>
        <p className="empty__body mono small">{String(this.state.err.message).slice(0, 300)}</p>
        <button className="btn btn--accent" onClick={() => this.setState({ err: null })}>
          {tr ? "Yeniden dene" : "Try again"}
        </button>
      </section>
    );
  }
}
