import { Component, type ReactNode } from "react";

/** If something in here breaks, only this part says so, and it tries again by itself. The rest of the page stays. */
export default class Guard extends Component<{ what: string; children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  private again = 0;
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidCatch() {
    window.clearTimeout(this.again);
    this.again = window.setTimeout(() => this.setState({ broken: false }), 3000);
  }
  componentWillUnmount() {
    window.clearTimeout(this.again);
  }
  render() {
    return this.state.broken ? <p className="p-5" role="status" data-testid="broken">{this.props.what} could not be shown. Trying again every few seconds. Your work is not affected.</p> : this.props.children;
  }
}
