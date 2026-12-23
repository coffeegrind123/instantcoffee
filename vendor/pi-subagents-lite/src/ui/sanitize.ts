/**
 * Text this extension did not write, made safe to paint.
 *
 * A child's answer, a tool's output and a provider's error body all reach the
 * terminal as rows. One surviving control sequence can repaint the screen, or
 * make the terminal reply on stdin as if the operator had typed. pi-tui's
 * `stripTerminalSequences` passes private modes and queries (`ESC[?1049h`,
 * `ESC[6n`), and pi's own `stripAnsi` is not exported.
 */

const CONTROL_SEQUENCE =
  /\u001B(?:\[[0-?]*[ -/]*[@-~]|[PX^_\]][^\u0007\u001B\u009C]*(?:\u0007|\u001B\\|\u009C))|\u009B[0-?]*[ -/]*[@-~]/g;

/** C0 but tab and newline, DEL, C1, and the bidi controls that reorder a line. */
const CONTROL_CHARACTER = /[\u0000-\u0008\u000B-\u001F\u007F-\u009F\p{Bidi_Control}\uFFF9-\uFFFB]/gu;

export function plainText(text: string): string {
  return text.replace(CONTROL_SEQUENCE, "").replace(CONTROL_CHARACTER, "");
}
