import math
FEE=.00175; SLIP=.0005; TAX=.15
def fee(v):return math.ceil((v*FEE+.01-1e-12)*100)/100
