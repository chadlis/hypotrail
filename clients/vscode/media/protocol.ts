// The document supplies the compiled host factories before loading this classic script.
declare const journeyPanelProtocol: JourneyPanelProtocol;
// The page model's compiled host factory (src/journey/models/page.ts), supplied the same way.
declare const journeyPageModel: { toPageModel(read: unknown, options?: Record<string, unknown>): any };
const Hypotrail: HypotrailNamespace = { protocol: journeyPanelProtocol, pageModel: journeyPageModel, copy: {}, components: {}, parts: {} };

Object.defineProperty(globalThis, "Hypotrail", { value: Hypotrail });
