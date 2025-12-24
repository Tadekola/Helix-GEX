import numpy as np
from scipy.stats import norm

class BlackScholes:
    """
    Vectorized Black-Scholes calculator for Options Pricing and Greeks.
    """
    
    @staticmethod
    def d1(S, K, T, r, sigma):
        """
        Calculate d1 term.
        S: Spot Price
        K: Strike Price
        T: Time to Expiration (in years)
        r: Risk-free rate
        sigma: Implied Volatility
        """
        # Avoid division by zero for 0DTE (use small epsilon)
        T = np.maximum(T, 1e-5)
        sigma = np.maximum(sigma, 1e-4)
        
        return (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))

    @staticmethod
    def d2(d1, T, sigma):
        T = np.maximum(T, 1e-5)
        return d1 - sigma * np.sqrt(T)

    @staticmethod
    def gamma(S, K, T, r, sigma):
        """
        Calculate Gamma: Rate of change of Delta with respect to underlying price.
        Gamma is the same for Calls and Puts.
        """
        d1_val = BlackScholes.d1(S, K, T, r, sigma)
        T = np.maximum(T, 1e-5)
        sigma = np.maximum(sigma, 1e-4)
        
        pdf_d1 = norm.pdf(d1_val)
        return pdf_d1 / (S * sigma * np.sqrt(T))

    @staticmethod
    def delta(S, K, T, r, sigma, option_type='call'):
        d1_val = BlackScholes.d1(S, K, T, r, sigma)
        
        if option_type == 'call':
            return norm.cdf(d1_val)
        else:
            return norm.cdf(d1_val) - 1

    @staticmethod
    def vega(S, K, T, r, sigma):
        d1_val = BlackScholes.d1(S, K, T, r, sigma)
        T = np.maximum(T, 1e-5)
        return S * norm.pdf(d1_val) * np.sqrt(T) / 100  # Scaled for % change
