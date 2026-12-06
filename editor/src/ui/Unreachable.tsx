/*
 * The panel is not answering at this address.
 *
 * §4.3: the token outlives a DHCP lease, so the address this page was opened
 * at may simply have moved. The editor probes `slate-<mac6>.local` in the
 * background; this view is what the person sees while that happens.
 */

interface Props {
  /** The origin the editor is moving to, once the panel has answered there. */
  movingTo: string | null
  /** The mDNS origin being probed, or null when the editor is not probing one. */
  searching: string | null
  onRetry: () => void
}

export function Unreachable({ movingTo, searching, onRetry }: Props) {
  return (
    <main className="access-view">
      <div className="card">
        <h1 className="card__title">
          {movingTo === null ? 'The panel is not answering' : 'Found it — moving over'}
        </h1>
        {movingTo !== null ? (
          <p className="card__note">
            The panel answered at <code>{movingTo}</code>. Opening the editor there. It is a new
            address, so a panel with a PIN asks for it again.
          </p>
        ) : searching !== null ? (
          <p className="card__note">
            Nothing answered at <code>{window.location.host}</code>. If its address changed, the
            panel still advertises itself as <code>{new URL(searching).host}</code> and this page
            is trying that now. The address is also on the panel's own screen.
          </p>
        ) : (
          <p className="card__note">
            Nothing answered at <code>{window.location.host}</code>. Check that the panel is on and
            connected to your network. Its address is on the panel's own screen.
          </p>
        )}
        <button className="button" type="button" onClick={onRetry}>
          Try again
        </button>
      </div>
    </main>
  )
}
