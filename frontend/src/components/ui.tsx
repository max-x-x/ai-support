import type { Conversation } from "../api";
import { statusText } from "../api";

export function Logo({ white = false }: { white?: boolean }) {
  return (
    <img
      className="logo"
      src={`/brand/softline${white ? "-white" : ""}.png`}
      alt="Софтлайн Решения"
    />
  );
}
export function ErrorNote({ message }: { message: string }) {
  return message ? (
    <div className="error-note" role="alert">
      {message}
    </div>
  ) : null;
}
export function Avatar({
  name,
  small = false,
}: {
  name: string;
  small?: boolean;
}) {
  return (
    <span className={`avatar ${small ? "small" : ""}`}>
      {name.slice(0, 1).toUpperCase()}
    </span>
  );
}
export function Status({ conversation }: { conversation: Conversation }) {
  return (
    <span className={`status ${conversation.status}`}>
      <i />
      {statusText[conversation.status]}
    </span>
  );
}
