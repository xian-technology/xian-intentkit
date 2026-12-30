import { useQuery } from "@tanstack/react-query";
import { metadataApi } from "@/lib/api";

export function useXianNetworks(enabled = true) {
  const { data = [], isPending, isError } = useQuery({
    queryKey: ["metadata", "xian-networks"],
    queryFn: metadataApi.getXianNetworks,
    enabled,
    retry: false,
  });
  const networks = isError ? [] : data;
  return {
    networks,
    initialNetwork: networks.length === 1 ? networks[0] : "",
    unavailable: isPending ? "Loading networks…" : isError
      ? "Could not load Xian networks" : "No Xian networks configured",
  };
}
