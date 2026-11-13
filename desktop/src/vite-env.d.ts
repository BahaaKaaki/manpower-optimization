/// <reference types="vite/client" />

/** The app version from desktop/package.json, injected by vite.config.ts. */
declare const __APP_VERSION__: string;

interface ImportMetaEnv {
  /** Empty string = same-origin API (hosted Docker / Azure). Undefined = use dev proxy or desktop default. */
  readonly VITE_API_BASE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
