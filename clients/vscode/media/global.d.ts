// The shared namespace of the webview's classic scripts (media/*.ts), filled in script order (src/journey/html.ts).
type JourneyAttribute = string | number | boolean | EventListener | Record<string, string | number> | null | undefined;
type JourneyAttributes = Record<string, JourneyAttribute>;
type JourneyChild = Node | string | number | false | null | undefined | JourneyChild[];

type JourneyPanelMessage = Record<string, unknown> & { v: 2; type: string };

type JourneyPanelProtocol = {
  VERSION: number;
  envelope(type: string, fields?: Record<string, unknown>): unknown;
  validateIncoming(value: unknown): JourneyPanelMessage | null;
  validateOutgoing(value: unknown): JourneyPanelMessage | null;
};

type JourneyVsCodeApi = { postMessage(message: unknown): void; getState?(): unknown; setState?(state: unknown): void };

// A registered view: `render(snapshot, ctx)` draws a part of the page; `onMessage` sees every validated message.
type JourneyView = {
  name: string;
  stage: string;
  views?: string[];
  outcomes?: string[];
  render?(snapshot: any, ctx: any): Node | Node[] | null;
  onMessage?(message: JourneyPanelMessage, ctx: any): boolean | void;
};

interface HypotrailNamespace {
  protocol: JourneyPanelProtocol;
  copy: Record<string, any>;
  components: Record<string, any>;
  parts: Record<string, any>;
  [key: string]: any;
}

declare function acquireVsCodeApi(): JourneyVsCodeApi;
