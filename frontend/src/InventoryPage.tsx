import { useSearchParams } from "react-router";
import { ErrorMessage } from "./ErrorMessage";
import { useApiQuery } from "./session";

const PAGE_SIZE = 50;

interface Warehouse {
  id: number;
  name: string;
}

interface StockRow {
  product_id: number;
  sku: string;
  name: string;
  price: string;
  quantity: number;
}

const positiveInteger = (value: string | null) => (value && /^[1-9]\d*$/.test(value) ? Number(value) : null);

export function InventoryPage() {
  // The choice lives in the address, so it survives switching accounts: asking for the other
  // company's warehouse then shows the server's "not found".
  const [params, setParams] = useSearchParams();
  const warehouses = useApiQuery<Warehouse[]>(["warehouses"], "/warehouses");
  const selected = positiveInteger(params.get("warehouse")) ?? warehouses.data?.[0]?.id ?? null;
  const page = positiveInteger(params.get("page")) ?? 1;

  // One row more than shown: its presence says whether there is a next page.
  const stock = useApiQuery<StockRow[]>(
    ["stock", selected, page],
    `/warehouses/${selected}/stock?limit=${PAGE_SIZE + 1}&offset=${(page - 1) * PAGE_SIZE}`,
    selected !== null,
  );

  const show = (warehouse: number, page: number) => setParams({ warehouse: String(warehouse), page: String(page) });
  const rows = stock.data?.slice(0, PAGE_SIZE);
  const hasNext = (stock.data?.length ?? 0) > PAGE_SIZE;

  return (
    <>
      <h1>Products and stock</h1>
      <ErrorMessage error={warehouses.error} />
      {warehouses.isLoading && <p>Loading…</p>}
      {warehouses.data?.length === 0 && <p>No warehouses yet.</p>}
      {warehouses.data && warehouses.data.length > 0 && (
        <label className="narrow-field">
          Warehouse
          <select value={selected ?? ""} onChange={(e) => show(Number(e.target.value), 1)}>
            {!warehouses.data.some((w) => w.id === selected) && <option value={selected ?? ""}>Choose a warehouse</option>}
            {warehouses.data.map((w) => (
              <option key={w.id} value={w.id}>{w.name}</option>
            ))}
          </select>
        </label>
      )}
      <ErrorMessage error={stock.error} />
      {stock.isLoading && <p>Loading…</p>}
      {rows && rows.length === 0 && <p>No products here.</p>}
      {selected !== null && rows && rows.length > 0 && (
        <>
          <table>
            <thead>
              <tr><th>SKU</th><th>Product</th><th>Price</th><th>Quantity</th></tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.product_id}>
                  <td>{row.sku}</td>
                  <td>{row.name}</td>
                  <td className="number">{row.price}</td>
                  <td className="number">{row.quantity}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {(page > 1 || hasNext) && (
            <p className="row">
              <button disabled={page === 1} onClick={() => show(selected, page - 1)}>Previous</button>
              <span>Page {page}</span>
              <button disabled={!hasNext} onClick={() => show(selected, page + 1)}>Next</button>
            </p>
          )}
        </>
      )}
    </>
  );
}
