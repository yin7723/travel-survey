const Api = {
  async getCountries() {
    const response = await fetch("/api/v1/countries");
    return Api._read(response);
  },

  async submitVote(countryCodes, queryParams) {
    const response = await fetch("/api/v1/votes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        country_codes: countryCodes,
        user_info: { query_params: queryParams },
      }),
    });
    return Api._read(response);
  },

  async getVoteStatus(receiptId) {
    const response = await fetch(`/api/v1/votes/status/${receiptId}`);
    return Api._read(response);
  },

  async getResults(hours = 24) {
    const response = await fetch(`/api/v1/results?hours=${hours}`);
    return Api._read(response);
  },

  async _read(response) {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.error?.message || "Request failed");
      error.status = response.status;
      error.code = data.error?.code;
      throw error;
    }
    return data;
  },
};
