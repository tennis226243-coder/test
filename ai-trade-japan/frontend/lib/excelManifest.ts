/** Excel アドインのマニフェスト（Excel にアドインを登録するための XML）。秘密情報は含まない。 */
export const ADDIN_ID = "6f4c2a8e-3b1d-4e7a-9c55-2d8f0b7e1a93";

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function originOf(req: Request): string {
  const url = new URL(req.url);
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? url.host;
  const proto = req.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");
  return `${proto.split(",")[0]!.trim()}://${host.split(",")[0]!.trim()}`;
}

export function manifestXml(origin: string): string {
  const o = esc(origin);
  return `<?xml version="1.0" encoding="UTF-8"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="TaskPaneApp">
  <Id>${ADDIN_ID}</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>AI TRADE JAPAN</ProviderName>
  <DefaultLocale>ja-JP</DefaultLocale>
  <DisplayName DefaultValue="AI TRADE JAPAN RSS 中継"/>
  <Description DefaultValue="MARKETSPEED II RSS の値を読み、AI TRADE JAPAN に送ります（発注はしません）"/>
  <IconUrl DefaultValue="${o}/icon-192.png"/>
  <HighResolutionIconUrl DefaultValue="${o}/icon-512.png"/>
  <SupportUrl DefaultValue="${o}/import"/>
  <AppDomains>
    <AppDomain>${o}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Workbook"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="${o}/excel-addin"/>
  </DefaultSettings>
  <Permissions>ReadDocument</Permissions>
</OfficeApp>
`;
}

