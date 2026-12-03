/** Replaced by the product exporter for every standalone source package. */
export const PRODUCT: { profile: string; standalone: boolean; modules: readonly string[] } = {
  profile: "erp",
  standalone: false,
  modules: [],
};

export const IS_STANDALONE = PRODUCT.standalone;
