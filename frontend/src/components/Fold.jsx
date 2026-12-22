/** Content that opens and closes in place; closed, it can't be reached by keyboard. */
export default function Fold({ open, id, children }) {
  return (
    <div className="fold" data-open={open} id={id}>
      <div>{children}</div>
    </div>
  );
}
