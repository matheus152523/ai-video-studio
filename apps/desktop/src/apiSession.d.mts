export interface ApiSessionClientOptions {
  apiBase: string;
  fetchImpl: typeof fetch;
  getBootstrapToken: () => Promise<string>;
  enabled: () => boolean;
  now?: () => number;
}

export interface ApiSessionClient {
  ensure(forceBootstrap?: boolean): Promise<void>;
  fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response>;
  revoke(): Promise<void>;
}

export function createApiSessionClient(options: ApiSessionClientOptions): ApiSessionClient;
