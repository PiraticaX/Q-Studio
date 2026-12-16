type UsageState = {enabled: boolean; configured: boolean};
export type LocalModelStatus = {
  selected: string; memory: number; availableBytes: number; supported: boolean; runtime: string; chatting: boolean;
  transfer: null | {id: string; done: number; phase: string};
  models: {id: string; name: string; bytes: number; minRAM: number; installed: boolean; license: string; quantization: string}[];
};
export type ModelMessage = {role: "user" | "assistant" | "system"; content: string};
declare global {
  interface Window {
    qstudioDesktop?: {
      status(): Promise<UsageState>;
      consent(enabled: boolean): Promise<UsageState>;
      reset(): Promise<UsageState>;
      openData(): Promise<string>;
      copilot?: {
        status(): Promise<LocalModelStatus>;
        install(id: string): Promise<void>;
        import(id: string): Promise<void>;
        select(id: string): Promise<void>;
        remove(id: string): Promise<void>;
        chat(messages: ModelMessage[]): Promise<string>;
        cancel(): Promise<void>;
        cancelInstall(): Promise<void>;
      };
    };
  }
}
export const desktop = window.qstudioDesktop;
