import React, { useEffect, useState } from "react";
import { desktop } from "../../lib/desktop";
import { Button, Panel, Notice } from "../../components/ui";

export function DesktopSettings() {
  const [status, setStatus] = useState<{enabled: boolean; configured: boolean}>();
  const [error, setError] = useState("");
  useEffect(() => { desktop?.status().then(setStatus).catch(() => setError("Unable to read local privacy settings.")); }, []);
  function update(action: Promise<{enabled: boolean; configured: boolean}>) {
    action.then(setStatus).catch(() => setError("Unable to save local privacy settings."));
  }
  return <div className="page stack lg">
    <h1>Desktop settings</h1>
    <Panel title="Privacy & Usage Statistics">
      <p>Optional usage statistics count participating installations. When enabled and connected to a configured collector, Q-Studio sends a random installation ID, platform, app version and UTC day. Projects, experiments, prompts and files stay on the device.</p>
      {status && <div className="row wrap">
        <label className="row"><input type="checkbox" checked={status.enabled}
          onChange={e => update(desktop!.consent(e.target.checked))} />Send optional usage statistics</label>
        <Button onClick={() => update(desktop!.reset())}>Reset ID and turn off</Button>
      </div>}
      {status && !status.configured && <Notice>This build has no usage collector configured.</Notice>}
    </Panel>
    <Panel title="Local research data"><Button onClick={() => desktop!.openData().then(message => setError(message)).catch(() => setError("Unable to open data folder."))}>Show data folder</Button>
      <p>Close Q-Studio completely before copying the data folder for a cold backup. Retain the original until the copy has been verified.</p></Panel>
    {error && <p role="alert">{error}</p>}
  </div>;
}
