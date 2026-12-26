export type AttributeValue = string | number | boolean | string[] | number[] | boolean[];
export type Attributes = Record<string, AttributeValue | undefined>;

/** False when it is turned off, a setting is missing or another tracer is already running. */
export const started: boolean;

/** Adds your own data, such as an order ID, to the request being handled. */
export function setAttributes(attributes: Attributes): void;

/** Reports an error your code handled, with the request it happened in. */
export function captureError(error: unknown, attributes?: Attributes): void;

/** Sends everything still waiting. Await it before calling process.exit(). */
export function flush(): Promise<void>;
