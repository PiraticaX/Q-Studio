type UsageState = {enabled: boolean; configured: boolean};
declare global {
  interface Window {
    qstudioDesktop?: {
      status(): Promise<UsageState>;
      consent(enabled: boolean): Promise<UsageState>;
      reset(): Promise<UsageState>;
      openData(): Promise<string>;
    };
  }
}
export const desktop = window.qstudioDesktop;
