import type { PortfolioSnapshot } from "../../shared/types";
import { Stat } from "./Stat";

type Props = { data: PortfolioSnapshot };

export function PortfolioPanel({ data }: Props) {
  return (
    <section className="panel">
      <h2>Portfolio</h2>
      <p className="panel-sub">Current versions in farther.portfolio.* (out = CURRENT_OUT)</p>
      <div className="stats stats-wide">
        <Stat label="Advisors" value={data.currentAdvisors} />
        <Stat label="Clients" value={data.currentClients} />
        <Stat label="Accounts" value={data.currentAccounts} />
        <Stat label="Holdings" value={data.currentHoldings} />
        <Stat label="Securities" value={data.currentSecurities} />
        <Stat label="Clients last 1h" value={data.clientsLast1h} />
        <Stat label="Clients last 24h" value={data.clientsLast24h} />
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Client</th>
              <th>Advisor</th>
              <th>Name</th>
              <th>Ver</th>
              <th>In</th>
            </tr>
          </thead>
          <tbody>
            {data.recent.length === 0 ? (
              <tr>
                <td colSpan={5} className="meta">
                  No current clients yet.
                </td>
              </tr>
            ) : (
              data.recent.map((row) => (
                <tr key={`${row.clientId}-${row.versionNumber}`}>
                  <td className="mono">{row.clientId}</td>
                  <td className="mono">{row.advisorId}</td>
                  <td>
                    {row.firstName} {row.lastName}
                  </td>
                  <td>{row.versionNumber}</td>
                  <td>{new Date(row.inAt).toLocaleString()}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
