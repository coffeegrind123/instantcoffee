/**
 * The conversation viewer bound to one agent, for both places that open it: the
 * widget's own navigation (events.ts) and the /agents menu.
 */

import type { ExtensionContext } from "@earendil-works/pi-coding-agent";
import { isBusyRecord } from "../agents/record-activity.ts";
import { getManager, getStore } from "../shell.js";
import { SHORT_ID_LENGTH, type AgentRecord } from "../types.js";
import { steerReport } from "./action-report.ts";
import { ConversationViewer } from "./conversation-viewer.js";

type ViewerArgs = ConstructorParameters<typeof ConversationViewer>;

export function createAgentViewer(
  ctx: ExtensionContext,
  record: AgentRecord,
  session: ViewerArgs[1],
  tui: ViewerArgs[0],
  theme: ViewerArgs[3],
  keybindings: ViewerArgs[6],
  done: ViewerArgs[4],
): ConversationViewer {
  const manager = getManager();
  const shortId = record.id.slice(0, SHORT_ID_LENGTH);

  // Never rejects: the viewer does not await it, and an unhandled rejection
  // from a UI callback takes the process with it. A refusal is said out loud,
  // because the composer has already closed over what the operator typed.
  const steer = async (message: string): Promise<void> => {
    try {
      const sent = (await manager?.steer(record.id, message)) === true;
      if (sent) {
        return;
      }
      const report = steerReport(false, shortId, isBusyRecord(record) ? "steer" : "continue");
      ctx.ui.notify(report.text, report.level);
    } catch (err) {
      ctx.ui.notify(`Steer failed for ${shortId}: ${String(err)}`, "error");
    }
  };

  const stop = () => manager?.abort(record.id, "user");
  const viewer = new ConversationViewer(tui, session, record, theme, done, stop, keybindings, steer);
  viewer.setModelDisplayStyle(getStore().agent.modelDisplayStyle);
  return viewer;
}
